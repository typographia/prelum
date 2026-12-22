use std::collections::{BTreeMap, BTreeSet};

use torcular_syntax::lopdf::Error as LopdfError;
use torcular_syntax::{LazyDocument, DEFAULT_MAX_DECOMPRESSED_SIZE};

use crate::object::{self, Dictionary, Document, Object, ObjectId, Stream};
use crate::Error;

const MAX_COPY_DEPTH: usize = 256;
const MAX_PAGE_TREE_DEPTH: usize = 64;
/// Smallest `/UserUnit` accepted; smaller positive values are treated as
/// malformed so form matrices cannot overflow downstream number types.
const MIN_USER_UNIT: f64 = 1.0e-6;
/// Largest `/UserUnit` accepted; larger values are ignored as absurd.
const MAX_USER_UNIT: f64 = 1.0e6;

pub(crate) fn is_pdf(mime: &str, data: &[u8]) -> bool {
    mime == "application/pdf" || mime == "application/x-pdf" || has_pdf_magic(data)
}

fn has_pdf_magic(data: &[u8]) -> bool {
    let window = &data[..data.len().min(1024)];
    window.windows(5).any(|bytes| bytes == b"%PDF-")
}

/// Embeds page 1 of `data` as a Form XObject in `doc` and returns its id.
///
/// The page is normalized to the unit square expected by the `Op::Image`
/// placement CTM and oriented the way a viewer displays it:
///
/// - The inherited `/Rotate` attribute rotates the page clockwise in
///   90-degree steps, normalized modulo 360. Non-numeric values or values
///   that are not a multiple of 90 are ignored (treated as 0).
/// - The inherited `/UserUnit` attribute scales the page dimensions in
///   1/72-inch units. Non-numeric, non-finite, or non-positive values,
///   values outside `[1e-6, 1e6]`, and values whose scaled box overflows are
///   ignored (treated as 1.0). Non-unit values scale both `/BBox` and the
///   form content so the form's displayed size matches the source page;
///   `/Matrix` still maps it onto the unit square, and the destination
///   placement box carries the displayed size.
/// - `/BBox` remains in the source page's coordinate system (scaled by
///   `/UserUnit`); `/Matrix` applies the rotation and normalization.
///
/// The source's inherited `/MediaBox`, `/CropBox`, `/Resources` and `/Group`
/// are copied. Encrypted sources return [`Error::UnsupportedImage`]; malformed
/// sources (including dangling attribute references), invalid boxes,
/// unsupported content filters and missing objects return
/// [`Error::InvalidImage`].
const PAGE_MARKER: &[u8] = b"%PRELUM-PAGE:";

/// Split the scene's page-selection suffix off a PDF's bytes.
///
/// The suffix is a trailing PDF comment the scene appends when an image op
/// selects a page other than the first, so `Op::Image` keeps its public
/// shape while the writer still sees the selected page.
fn split_page(data: &[u8]) -> (&[u8], u32) {
    let Some(stripped) = data.strip_suffix(b"\n") else {
        return (data, 1);
    };
    let Some(line_start) = stripped
        .iter()
        .rposition(|&byte| byte == b'\n')
        .map(|at| at + 1)
    else {
        return (data, 1);
    };
    let Some(rest) = stripped[line_start..].strip_prefix(PAGE_MARKER) else {
        return (data, 1);
    };
    if line_start == 0
        || rest.is_empty()
        || !rest.iter().all(u8::is_ascii_digit)
    {
        return (data, 1);
    }
    let Ok(text) = std::str::from_utf8(rest) else {
        return (data, 1);
    };
    let Ok(page) = text.parse::<u32>() else {
        return (data, 1);
    };
    if page == 0 {
        return (data, 1);
    }
    (&data[..line_start - 1], page)
}

pub(crate) fn embed_page(doc: &mut Document, data: &[u8]) -> Result<ObjectId, Error> {
    let (data, page) = split_page(data);
    let mut lazy = match LazyDocument::open_bytes(data.to_vec()) {
        Ok(lazy) => lazy,
        Err(LopdfError::PasswordRequired)
        | Err(LopdfError::UnsupportedSecurityHandler(_)) => {
            return Err(Error::UnsupportedImage {
                mime: "application/pdf",
            });
        }
        Err(_) => return Err(Error::InvalidImage),
    };
    if lazy.shell().is_encrypted() || lazy.shell().was_encrypted() {
        return Err(Error::UnsupportedImage {
            mime: "application/pdf",
        });
    }
    let page_id = lazy
        .shell()
        .get_pages()
        .get(&page)
        .copied()
        .ok_or(Error::InvalidImage)?;
    let source = lazy.page_document(page_id).map_err(|_| Error::InvalidImage)?;
    let page = source
        .get_dictionary(page_id)
        .map_err(|_| Error::InvalidImage)?;
    let contents = page.get_opt(b"Contents").cloned();

    let media = match page_attribute(&source, page_id, b"MediaBox")? {
        Some(value) => parse_box(&source, &value)?,
        None => None,
    };
    let crop = match page_attribute(&source, page_id, b"CropBox")? {
        Some(value) => parse_box(&source, &value)?,
        None => None,
    };
    let bbox = match (media, crop) {
        (Some(media), Some(crop)) => intersect_boxes(media, crop)
            .ok_or(Error::InvalidImage)?,
        (Some(media), None) => media,
        (None, Some(crop)) => crop,
        (None, None) => return Err(Error::InvalidImage),
    };
    let rotation = match page_attribute(&source, page_id, b"Rotate")? {
        Some(value) => parse_rotation(&source, &value)?,
        None => 0,
    };
    let user_unit = match page_attribute(&source, page_id, b"UserUnit")? {
        Some(value) => parse_user_unit(&source, &value)?,
        None => 1.0,
    };
    let (user_unit, scaled_bbox) = match scale_box(bbox, user_unit) {
        Some(scaled) => (user_unit, scaled),
        None => (1.0, bbox),
    };
    let content = page_content(&source, contents)?;
    let content = apply_user_unit(content, user_unit);

    let mut map = BTreeMap::new();
    let resources = match page_attribute(&source, page_id, b"Resources")? {
        Some(value) => copy_object(&source, doc, &mut map, &value, 0)?,
        None => Object::Dictionary(Dictionary::new()),
    };
    let group = match page_attribute(&source, page_id, b"Group")? {
        Some(value) => Some(copy_object(&source, doc, &mut map, &value, 0)?),
        None => None,
    };

    let width = scaled_bbox[2] - scaled_bbox[0];
    let height = scaled_bbox[3] - scaled_bbox[1];
    if !width.is_finite() || !height.is_finite() || width <= 0.0 || height <= 0.0 {
        return Err(Error::InvalidImage);
    }
    let matrix = page_matrix(scaled_bbox, width, height, rotation);
    let max_float32 = f64::from(f32::MAX);
    if scaled_bbox
        .iter()
        .any(|value| !value.is_finite() || value.abs() > max_float32)
        || matrix
            .iter()
            .any(|value| !value.is_finite() || value.abs() > max_float32)
    {
        return Err(Error::InvalidImage);
    }

    let mut form = Dictionary::new();
    form.set("Type", object::name("XObject"));
    form.set("Subtype", object::name("Form"));
    form.set("FormType", object::number(1.0));
    form.set(
        "BBox",
        object::array(scaled_bbox.into_iter().map(object::number).collect()),
    );
    form.set(
        "Matrix",
        object::array(matrix.into_iter().map(object::number).collect()),
    );
    form.set("Resources", resources);
    if let Some(group) = group {
        form.set("Group", group);
    }
    object::add_stream(doc, form, content)
}

fn parse_rotation(doc: &Document, value: &Object) -> Result<u8, Error> {
    let value = dereference(doc, value)?;
    let quarter_turns = match value {
        Object::Integer(degrees) => {
            if degrees % 90 != 0 {
                return Ok(0);
            }
            degrees.rem_euclid(360) / 90
        }
        Object::Real(degrees) => {
            let degrees = f64::from(*degrees);
            if !degrees.is_finite() || degrees.fract() != 0.0 {
                return Ok(0);
            }
            let normalized = degrees.rem_euclid(360.0);
            if normalized != 0.0
                && normalized != 90.0
                && normalized != 180.0
                && normalized != 270.0
            {
                return Ok(0);
            }
            (normalized / 90.0) as i64
        }
        _ => return Ok(0),
    };
    Ok((quarter_turns % 4) as u8)
}

fn parse_user_unit(doc: &Document, value: &Object) -> Result<f64, Error> {
    let value = dereference(doc, value)?;
    let unit = match value {
        Object::Integer(value) => *value as f64,
        Object::Real(value) => f64::from(*value),
        _ => return Ok(1.0),
    };
    if unit.is_finite() && (MIN_USER_UNIT..=MAX_USER_UNIT).contains(&unit) {
        Ok(unit)
    } else {
        Ok(1.0)
    }
}

fn scale_box(bbox: [f64; 4], unit: f64) -> Option<[f64; 4]> {
    if unit == 1.0 {
        return Some(bbox);
    }
    let max_float32 = f64::from(f32::MAX);
    let scaled = bbox.map(|value| value * unit);
    if scaled
        .iter()
        .all(|value| value.is_finite() && value.abs() <= max_float32)
        && scaled[2] > scaled[0]
        && scaled[3] > scaled[1]
    {
        Some(scaled)
    } else {
        None
    }
}

fn apply_user_unit(content: Vec<u8>, unit: f64) -> Vec<u8> {
    if unit == 1.0 {
        return content;
    }
    let scale = crate::format_number(unit);
    let prefix = format!("{scale} 0 0 {scale} 0 0 cm\n");
    let mut scaled = Vec::with_capacity(prefix.len() + content.len());
    scaled.extend_from_slice(prefix.as_bytes());
    scaled.extend_from_slice(&content);
    scaled
}

fn page_matrix(bbox: [f64; 4], width: f64, height: f64, rotation: u8) -> [f64; 6] {
    match rotation % 4 {
        0 => [
            1.0 / width,
            0.0,
            0.0,
            1.0 / height,
            -bbox[0] / width,
            -bbox[1] / height,
        ],
        1 => [
            0.0,
            -1.0 / width,
            1.0 / height,
            0.0,
            -bbox[1] / height,
            bbox[2] / width,
        ],
        2 => [
            -1.0 / width,
            0.0,
            0.0,
            -1.0 / height,
            bbox[2] / width,
            bbox[3] / height,
        ],
        _ => [
            0.0,
            1.0 / width,
            -1.0 / height,
            0.0,
            bbox[3] / height,
            -bbox[0] / width,
        ],
    }
}

fn page_attribute(
    doc: &Document,
    page_id: ObjectId,
    key: &[u8],
) -> Result<Option<Object>, Error> {
    let mut current = page_id;
    let mut seen = BTreeSet::new();
    for _ in 0..MAX_PAGE_TREE_DEPTH {
        if !seen.insert(current) {
            return Err(Error::InvalidImage);
        }
        let dict = doc.get_dictionary(current).map_err(|_| Error::InvalidImage)?;
        if let Some(value) = dict.get_opt(key) {
            return Ok(Some(value.clone()));
        }
        let Some(parent) = dict
            .get_opt(b"Parent")
            .and_then(|value| value.as_reference().ok())
        else {
            return Ok(None);
        };
        current = parent;
    }
    Err(Error::InvalidImage)
}

fn dereference<'a>(doc: &'a Document, value: &'a Object) -> Result<&'a Object, Error> {
    doc.dereference(value)
        .map(|(_, value)| value)
        .map_err(|_| Error::InvalidImage)
}

fn parse_box(doc: &Document, value: &Object) -> Result<Option<[f64; 4]>, Error> {
    let value = dereference(doc, value)?;
    let Object::Array(items) = value else {
        return Ok(None);
    };
    if items.len() != 4 {
        return Ok(None);
    }
    let mut numbers = [0.0_f64; 4];
    for (slot, item) in numbers.iter_mut().zip(items) {
        let item = dereference(doc, item)?;
        *slot = match item {
            Object::Integer(value) => *value as f64,
            Object::Real(value) => f64::from(*value),
            _ => return Ok(None),
        };
    }
    if !numbers.iter().all(|value| value.is_finite()) {
        return Ok(None);
    }
    let x0 = numbers[0].min(numbers[2]);
    let y0 = numbers[1].min(numbers[3]);
    let x1 = numbers[0].max(numbers[2]);
    let y1 = numbers[1].max(numbers[3]);
    if x1 <= x0 || y1 <= y0 {
        return Ok(None);
    }
    Ok(Some([x0, y0, x1, y1]))
}

fn intersect_boxes(a: [f64; 4], b: [f64; 4]) -> Option<[f64; 4]> {
    let x0 = a[0].max(b[0]);
    let y0 = a[1].max(b[1]);
    let x1 = a[2].min(b[2]);
    let y1 = a[3].min(b[3]);
    if x1 > x0 && y1 > y0 {
        Some([x0, y0, x1, y1])
    } else {
        None
    }
}

fn page_content(doc: &Document, contents: Option<Object>) -> Result<Vec<u8>, Error> {
    let Some(contents) = contents else {
        return Ok(Vec::new());
    };
    if matches!(contents, Object::Null) {
        return Ok(Vec::new());
    }
    let mut streams = Vec::new();
    let mut seen = BTreeSet::new();
    collect_content_streams(doc, &contents, &mut streams, &mut seen, 0)?;
    let mut content = Vec::new();
    for stream in streams {
        let remaining = DEFAULT_MAX_DECOMPRESSED_SIZE
            .checked_sub(content.len())
            .ok_or(Error::InvalidImage)?;
        let decoded = stream
            .decompressed_content_with_limit(remaining)
            .map_err(|_| Error::InvalidImage)?;
        if !content.is_empty() {
            content.push(b'\n');
        }
        content.extend_from_slice(&decoded);
    }
    Ok(content)
}

fn collect_content_streams<'a>(
    doc: &'a Document,
    value: &'a Object,
    streams: &mut Vec<&'a Stream>,
    seen: &mut BTreeSet<ObjectId>,
    depth: usize,
) -> Result<(), Error> {
    if depth > MAX_COPY_DEPTH {
        return Err(Error::InvalidImage);
    }
    match value {
        Object::Null => Ok(()),
        Object::Stream(stream) => {
            streams.push(stream);
            Ok(())
        }
        Object::Array(items) => {
            for item in items {
                collect_content_streams(doc, item, streams, seen, depth + 1)?;
            }
            Ok(())
        }
        Object::Reference(id) => {
            if !seen.insert(*id) {
                return Err(Error::InvalidImage);
            }
            let value = doc.objects.get(id).ok_or(Error::InvalidImage)?;
            collect_content_streams(doc, value, streams, seen, depth + 1)
        }
        _ => Err(Error::InvalidImage),
    }
}

fn copy_object(
    source: &Document,
    destination: &mut Document,
    map: &mut BTreeMap<ObjectId, ObjectId>,
    value: &Object,
    depth: usize,
) -> Result<Object, Error> {
    if depth > MAX_COPY_DEPTH {
        return Err(Error::InvalidImage);
    }
    match value {
        Object::Null => Ok(Object::Null),
        Object::Boolean(value) => Ok(Object::Boolean(*value)),
        Object::Integer(value) => Ok(Object::Integer(*value)),
        Object::Real(value) => Ok(Object::Real(*value)),
        Object::Name(name) => Ok(Object::Name(name.clone())),
        Object::String(value, format) => Ok(Object::String(value.clone(), *format)),
        Object::Array(items) => {
            let mut copied = Vec::with_capacity(items.len());
            for item in items {
                copied.push(copy_object(
                    source,
                    destination,
                    map,
                    item,
                    depth + 1,
                )?);
            }
            Ok(Object::Array(copied))
        }
        Object::Dictionary(dict) => Ok(Object::Dictionary(copy_dictionary(
            source,
            destination,
            map,
            dict,
            &[],
            depth + 1,
        )?)),
        Object::Stream(stream) => {
            let dict = copy_dictionary(
                source,
                destination,
                map,
                &stream.dict,
                &[b"Length"],
                depth + 1,
            )?;
            let mut copied = Stream::new(dict, stream.content.clone());
            copied.allows_compression = stream.allows_compression;
            Ok(Object::Stream(copied))
        }
        Object::Reference(id) => copy_reference(source, destination, map, *id, depth + 1),
    }
}

fn copy_dictionary(
    source: &Document,
    destination: &mut Document,
    map: &mut BTreeMap<ObjectId, ObjectId>,
    dict: &Dictionary,
    skip: &[&[u8]],
    depth: usize,
) -> Result<Dictionary, Error> {
    let mut entries: Vec<(&[u8], &Object)> = dict
        .iter()
        .map(|(key, value)| (key.as_slice(), value))
        .collect();
    entries.sort_by(|a, b| a.0.cmp(b.0));
    let mut copied = Dictionary::with_capacity(entries.len());
    for (key, value) in entries {
        if skip.contains(&key) {
            continue;
        }
        copied.set(
            key,
            copy_object(source, destination, map, value, depth + 1)?,
        );
    }
    Ok(copied)
}

fn copy_reference(
    source: &Document,
    destination: &mut Document,
    map: &mut BTreeMap<ObjectId, ObjectId>,
    id: ObjectId,
    depth: usize,
) -> Result<Object, Error> {
    if let Some(&new_id) = map.get(&id) {
        return Ok(Object::Reference(new_id));
    }
    let object = source.objects.get(&id).ok_or(Error::InvalidImage)?;
    let new_id = object::add_object(destination, Object::Null)?;
    map.insert(id, new_id);
    let copied = copy_object(source, destination, map, object, depth)?;
    destination.set_object(new_id, copied);
    Ok(Object::Reference(new_id))
}

#[cfg(test)]
mod tests {
    use super::is_pdf;

    #[test]
    fn pdf_detection_uses_mime_and_magic() {
        assert!(is_pdf("application/pdf", b"anything"));
        assert!(is_pdf("application/octet-stream", b"%PDF-1.7\n"));
        assert!(is_pdf("image/png", b"%PDF-1.7\n"));
        assert!(!is_pdf("image/png", b"\x89PNG\r\n\x1a\n"));
        assert!(!is_pdf("application/octet-stream", b"GIF89a"));
    }
}
