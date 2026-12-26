mod font;
mod image;
mod object;
mod opentype;
mod pdf_image;
mod sfnt;
mod subset;

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::io::Write;
use std::sync::Arc;

use prelum_scene::{
    CodeSpace, Colour, Font, FontId, MaskShape, Op, Paint, PlacedGlyph, Point, Scene, Segment,
    Shading, TileShape, Tiling,
};
use prelum_type1::{Path, Segment as OutlineSegment};

pub use crate::font::Type1Program;
use crate::image::ImageData;
use crate::object::{DictExt, Dictionary, Document, Object, ObjectId};

pub const SP_PER_BP: f64 = 65_536.0 * 7227.0 / 7200.0;

#[must_use]
pub fn sp_to_bp(sp: i32) -> f64 {
    const UNITS: i128 = 7227 * 65_536;
    let magnitude = i128::from(sp).abs() * 7200 * 1_000_000;
    let scaled = (magnitude + UNITS / 2) / UNITS;
    let value = scaled as f64 / 1_000_000.0;
    if sp < 0 {
        -value
    } else {
        value
    }
}

/// An OpenType or TrueType program a writer can embed whole.
///
/// The bytes are the sfnt file as read; the provider keeps the glyph-id and
/// glyph-name authority via [`Fonts::open_type_glyph_id`] and
/// [`Fonts::open_type_glyph_name`].
pub struct OpenTypeProgram<'a> {
    /// The sfnt font file as read.
    pub data: &'a [u8],
}

pub trait Fonts {
    fn outline(&self, font: &Font, code: u32) -> Option<Path>;

    /// The Type 1 program to embed for `font`, when text should be set in it
    /// rather than drawn as outlines.
    ///
    /// The default is no program, so a provider that only draws outlines keeps
    /// working and the writer falls back to them.
    fn type1_program(&self, _font: &Font) -> Option<Type1Program<'_>> {
        None
    }

    /// The PDF driver's fake slant/extend transform for `font`, when its map
    /// line carried `SlantFont`/`ExtendFont` (pdftexdir/mapfile.c).  `None`
    /// leaves the program's own `FontMatrix`.
    fn type1_transform(&self, _font: &Font) -> Option<(f64, f64)> {
        None
    }

    /// The OpenType/TrueType program to embed for `font`, when text should be
    /// set in a Type 0 font instead of outlines.
    fn open_type_program(&self, _font: &Font) -> Option<OpenTypeProgram<'_>> {
        None
    }

    /// The width of a code in `font`'s metrics (TFM), in 1/1000 em.
    ///
    /// `/Widths` for a Type 1 font covers every code between `/FirstChar` and
    /// `/LastChar`, including codes the page never drew.  The provider
    /// answers those from the TFM the page was laid out with; `None` falls
    /// back to the embedded Type 1 program's own widths.
    fn type1_width(&self, _font: &Font, _code: u32) -> Option<f64> {
        None
    }

    /// The glyph id a scene glyph code names in `font`'s OpenType program.
    fn open_type_glyph_id(&self, _font: &Font, _code: u32) -> Option<u16> {
        None
    }

    /// The PostScript name of a glyph id in `font`'s OpenType program.
    fn open_type_glyph_name(&self, _font: &Font, _glyph: u16) -> Option<&[u8]> {
        None
    }
}

impl Fonts for prelum_type1::Library {
    fn outline(&self, font: &Font, code: u32) -> Option<Path> {
        prelum_type1::Library::outline(self, &font.name, code, font.size)
            .ok()
            .flatten()
    }

    fn type1_program(&self, font: &Font) -> Option<Type1Program<'_>> {
        let data = prelum_type1::Library::program(self, &font.name)?;
        let parsed = prelum_type1::Library::get(self, &font.name)?;
        Some(Type1Program {
            data,
            encoding: Some(parsed.encoding()),
        })
    }
}

/// A PDF header version.
///
/// The writer accepts PDF 1.0 through 1.7 and PDF 2.0; anything else is
/// [`Error::InvalidVersion`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PdfVersion {
    pub major: u8,
    pub minor: u8,
}

impl Default for PdfVersion {
    fn default() -> PdfVersion {
        PdfVersion { major: 1, minor: 7 }
    }
}

/// Document information entries beyond the constant `Producer`.
///
/// Dates are never written; a caller that needs a reproducible file gets the
/// same bytes on every run.
#[derive(Clone, Debug, PartialEq, Eq, Default)]
pub struct Metadata {
    pub title: Option<String>,
    pub author: Option<String>,
    pub subject: Option<String>,
    pub keywords: Option<String>,
    pub creator: Option<String>,
}

/// A named or explicit destination in scene coordinates.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Destination {
    /// The top of a page, 1-based.
    Page(usize),
    /// A point on a page, in scene scaled points from the top left.
    Position { page: usize, x: i32, y: i32 },
}

/// What a link annotation does.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum LinkTarget {
    /// Open a URI.
    Uri(String),
    /// Jump to a destination in this document.
    Destination(Destination),
}

/// One link annotation on a page.
#[derive(Clone, Debug, PartialEq)]
pub struct LinkAnnotation {
    /// The 1-based page the annotation belongs to.
    pub page: usize,
    /// The annotation rectangle in scene scaled points, top-left y-down:
    /// `[x0, y0, x1, y1]`.
    pub rect: [i32; 4],
    /// The action or destination.
    pub target: LinkTarget,
    /// PDF `/Border`, default `[0 0 0]`.
    pub border: Option<[f64; 3]>,
}

/// One entry in the document outline tree.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OutlineEntry {
    pub title: String,
    pub destination: Destination,
    pub children: Vec<OutlineEntry>,
}

/// Options for [`write_with`].
#[derive(Clone, Debug, PartialEq, Default)]
pub struct WriteOptions {
    /// Compress generated streams with FlateDecode (deterministic zlib).
    pub compress: bool,
    /// The PDF version in the header; default 1.7.
    pub version: PdfVersion,
    /// Optional document information fields.
    pub metadata: Metadata,
    /// Optional catalog `/Lang`.
    pub language: Option<String>,
    /// Link annotations keyed by 1-based page.
    pub annotations: Vec<LinkAnnotation>,
    /// Document outline tree; omitted when empty.
    pub outlines: Vec<OutlineEntry>,
}

/// One raw PDF object the engine's backend primitives created.
///
/// `\pdfobj` writes object bodies the normal scene writer never sees:
/// token-list objects are arbitrary PDF fragments, and stream objects hold
/// bytes copied verbatim from a file.  `number` is pdfTeX's object number,
/// kept for deterministic ordering; the writer renumbers objects into its
/// own table.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PdfObject {
    pub number: i32,
    pub stream: bool,
    pub attr: Vec<u8>,
    pub data: Vec<u8>,
}

#[derive(Clone, Debug, PartialEq, Eq, Default)]
pub struct Report {
    pub pages: usize,
    pub objects: usize,
    pub glyphs: usize,
    pub images: usize,
    pub masks: usize,
    pub groups: usize,
    pub shadings: usize,
    pub tilings: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    UnterminatedPage,
    NoOutline { font: FontId, code: u32 },
    UnknownMask { id: u64 },
    UnsupportedImage { mime: &'static str },
    InvalidImage,
    InvalidShading,
    InvalidTiling,
    InvalidPage { page: usize, pages: usize },
    InvalidVersion,
    Format,
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::UnterminatedPage => f.write_str("the scene ends without a page break"),
            Error::NoOutline { font, code } => {
                write!(f, "glyph {code} of font {} has no outline", font.0)
            }
            Error::UnknownMask { id } => write!(f, "mask {id} was used before it was defined"),
            Error::UnsupportedImage { mime } => write!(f, "unsupported image type {mime}"),
            Error::InvalidImage => f.write_str("invalid image data"),
            Error::InvalidShading => f.write_str("a shading has no colour stops"),
            Error::InvalidTiling => f.write_str("a tiling pattern has a zero step"),
            Error::InvalidPage { page, pages } => {
                write!(f, "page {page} is outside the document's {pages} pages")
            }
            Error::InvalidVersion => f.write_str("the PDF version is invalid"),
            Error::Format => f.write_str("the output sink failed"),
        }
    }
}

impl std::error::Error for Error {}

pub fn write(scene: &Scene, fonts: &dyn Fonts, out: &mut dyn Write) -> Result<Report, Error> {
    write_with(scene, fonts, &WriteOptions::default(), out)
}

/// Like [`write`], with optional metadata, annotations, outlines, compression
/// and PDF-version controls.
pub fn write_with(
    scene: &Scene,
    fonts: &dyn Fonts,
    options: &WriteOptions,
    out: &mut dyn Write,
) -> Result<Report, Error> {
    write_with_objects(scene, fonts, options, &[], out)
}

/// Like [`write_with`], plus raw backend objects created by `\pdfobj`.
pub fn write_with_objects(
    scene: &Scene,
    fonts: &dyn Fonts,
    options: &WriteOptions,
    objects: &[PdfObject],
    out: &mut dyn Write,
) -> Result<Report, Error> {
    let (bytes, report) = document(scene, fonts, options, objects)?;
    out.write_all(&bytes).map_err(|_| Error::Format)?;
    Ok(report)
}

fn valid_version(version: PdfVersion) -> bool {
    match version.major {
        1 => version.minor <= 7,
        2 => version.minor == 0,
        _ => false,
    }
}

fn document(
    scene: &Scene,
    fonts: &dyn Fonts,
    options: &WriteOptions,
    objects: &[PdfObject],
) -> Result<(Vec<u8>, Report), Error> {
    if !valid_version(options.version) {
        return Err(Error::InvalidVersion);
    }
    let mut doc = object::new_document_with_version(options.version);
    let catalog_id = object::add_object(&mut doc, Object::Dictionary(Dictionary::new()))?;
    let pages_id = object::add_object(&mut doc, Object::Dictionary(Dictionary::new()))?;
    let mut report = Report::default();
    let mut page_ids = Vec::new();
    let mut page_heights = Vec::new();
    let text_metrics = collect_text_metrics(scene);
    {
        let mut renderer = Renderer {
            doc: &mut doc,
            fonts,
            report: &mut report,
            text_metrics: &text_metrics,
            text_fonts: BTreeMap::new(),
            font_count: 0,
            page_height: 0.0,
        };
        for page in scene.pages() {
            let Some(size) = page.size else {
                return Err(Error::UnterminatedPage);
            };
            let mut context = PageContext {
                width: sp_to_bp(size.width),
                height: sp_to_bp(size.height),
                masks: BTreeMap::new(),
            };
            renderer.page_height = context.height;
            let mut content = Content::new();
            renderer.render_ops(scene, page.ops, &mut content, &mut context)?;
            content.close_clips();
            let resources = content.resources_value();
            let content_id = object::add_stream(
                renderer.doc,
                Dictionary::new(),
                content.data.into_bytes(),
            )?;
            let mut dict = Dictionary::new();
            dict.set("Type", object::name("Page"));
            dict.set("Parent", object::reference(pages_id));
            dict.set(
                "MediaBox",
                object::array(vec![
                    object::number(0.0),
                    object::number(0.0),
                    object::number(round_decimal(context.width, 3)),
                    object::number(round_decimal(context.height, 3)),
                ]),
            );
            dict.set("Resources", resources);
            dict.set("Contents", object::reference(content_id));
            let page_id = object::add_object(renderer.doc, Object::Dictionary(dict))?;
            page_ids.push(page_id);
            page_heights.push(context.height);
            renderer.report.pages += 1;
        }
    }
    add_annotations(&mut doc, options, &page_ids, &page_heights)?;
    let outlines_id = if options.outlines.is_empty() {
        None
    } else {
        Some(add_outlines(
            &mut doc,
            &options.outlines,
            &page_ids,
            &page_heights,
        )?)
    };
    let mut info = Dictionary::new();
    info.set(
        "Producer",
        object::string(&format!("Prelum {}", env!("CARGO_PKG_VERSION"))),
    );
    for (key, value) in [
        ("Title", options.metadata.title.as_deref()),
        ("Author", options.metadata.author.as_deref()),
        ("Subject", options.metadata.subject.as_deref()),
        ("Keywords", options.metadata.keywords.as_deref()),
        ("Creator", options.metadata.creator.as_deref()),
    ] {
        if let Some(value) = value {
            info.set(key, object::text_string(value));
        }
    }
    let info_id = object::add_object(&mut doc, Object::Dictionary(info))?;
    let mut catalog = Dictionary::new()
        .with("Type", object::name("Catalog"))
        .with("Pages", object::reference(pages_id));
    if let Some(language) = &options.language {
        catalog.set("Lang", object::string(language));
    }
    if let Some(outlines_id) = outlines_id {
        catalog.set("Outlines", object::reference(outlines_id));
    }
    doc.set_object(catalog_id, Object::Dictionary(catalog));
    let mut tree = Dictionary::new();
    tree.set("Type", object::name("Pages"));
    tree.set("Count", object::number(page_ids.len() as f64));
    tree.set(
        "Kids",
        object::array(
            page_ids
                .iter()
                .map(|&id| object::reference(id))
                .collect(),
        ),
    );
    doc.set_object(pages_id, Object::Dictionary(tree));
    doc.trailer.set("Root", object::reference(catalog_id));
    doc.trailer.set("Info", object::reference(info_id));
    let mut raw_replacements: BTreeMap<u32, Vec<u8>> = BTreeMap::new();
    for object in objects {
        if object.stream {
            // Stream objects become ordinary structured streams so the
            // writer owns `/Length` and optional compression.  Attribute
            // tokens are accepted but not yet merged into the dictionary.
            let _ = &object.attr;
            object::add_stream(&mut doc, Dictionary::new(), object.data.clone())?;
        } else {
            let id = object::add_object(&mut doc, Object::Null)?;
            let mut bytes = Vec::with_capacity(object.data.len() + 32);
            bytes.extend_from_slice(format!("{} 0 obj\n", id.0).as_bytes());
            bytes.extend_from_slice(&object.data);
            if let Some(&last) = object.data.last() {
                if last != b'\n' {
                    bytes.push(b'\n');
                }
            }
            bytes.extend_from_slice(b"endobj\n");
            raw_replacements.insert(id.0, bytes);
        }
    }
    if options.compress {
        doc.compress();
    }
    report.objects = doc.objects.len();
    let bytes = object::save_document(&mut doc)?;
    let bytes = if raw_replacements.is_empty() {
        bytes
    } else {
        splice_raw_objects(bytes, &raw_replacements)?
    };
    Ok((bytes, report))
}

/// Replace placeholder objects in a serialized PDF and rebuild its classic
/// cross-reference table.  Raw objects may contain arbitrary bytes (a file
/// copied into a `/pdfobj file` has no dictionary wrapper), which the
/// structured object model cannot represent.
fn splice_raw_objects(
    pdf: Vec<u8>,
    replacements: &BTreeMap<u32, Vec<u8>>,
) -> Result<Vec<u8>, Error> {
    let mut xref_at = None;
    if pdf.len() >= 5 {
        for at in (0..=pdf.len() - 5).rev() {
            if &pdf[at..at + 5] == b"xref\n" && (at == 0 || pdf[at - 1] == b'\n') {
                xref_at = Some(at);
                break;
            }
        }
    }
    let xref_at = xref_at.ok_or(Error::Format)?;
    let mut at = xref_at + 5;
    let mut entries: BTreeMap<u32, (u32, u16, u8)> = BTreeMap::new();
    let trailer_at;
    loop {
        let line_end = pdf[at..]
            .iter()
            .position(|&byte| byte == b'\n')
            .map(|offset| at + offset)
            .ok_or(Error::Format)?;
        let line = std::str::from_utf8(&pdf[at..line_end]).map_err(|_| Error::Format)?;
        at = line_end + 1;
        if line == "trailer" {
            trailer_at = at;
            break;
        }
        let mut words = line.split_whitespace();
        let first: u32 = words
            .next()
            .ok_or(Error::Format)?
            .parse()
            .map_err(|_| Error::Format)?;
        let count: u32 = words
            .next()
            .ok_or(Error::Format)?
            .parse()
            .map_err(|_| Error::Format)?;
        for index in 0..count {
            let entry = pdf.get(at..at + 20).ok_or(Error::Format)?;
            let offset: u32 = std::str::from_utf8(&entry[..10])
                .map_err(|_| Error::Format)?
                .trim()
                .parse()
                .map_err(|_| Error::Format)?;
            let generation: u16 = std::str::from_utf8(&entry[11..16])
                .map_err(|_| Error::Format)?
                .trim()
                .parse()
                .map_err(|_| Error::Format)?;
            entries.insert(first + index, (offset, generation, entry[17]));
            at += 20;
        }
    }
    let startxref_at = pdf[trailer_at..]
        .windows(10)
        .position(|window| window == b"startxref\n")
        .map(|offset| trailer_at + offset)
        .ok_or(Error::Format)?;
    let trailer = &pdf[trailer_at..startxref_at];

    let mut in_use: Vec<(u32, usize)> = entries
        .iter()
        .filter(|(_, (_, _, kind))| *kind == b'n')
        .map(|(&id, &(offset, _, _))| (id, offset as usize))
        .collect();
    in_use.sort_by_key(|&(_, offset)| offset);
    let first = in_use.first().map(|&(_, offset)| offset).unwrap_or(xref_at);
    let mut out = pdf[..first].to_vec();
    let mut offsets: BTreeMap<u32, u32> = BTreeMap::new();
    for (index, &(id, start)) in in_use.iter().enumerate() {
        let end = in_use
            .get(index + 1)
            .map_or(xref_at, |&(_, next)| next);
        let slice = pdf.get(start..end).ok_or(Error::Format)?;
        offsets.insert(id, u32::try_from(out.len()).map_err(|_| Error::Format)?);
        match replacements.get(&id) {
            Some(replacement) => out.extend_from_slice(replacement),
            None => out.extend_from_slice(slice),
        }
    }
    let xref_start = u32::try_from(out.len()).map_err(|_| Error::Format)?;
    let max_id = entries.keys().next_back().copied().unwrap_or(0);
    out.extend_from_slice(b"xref\n");
    out.extend_from_slice(format!("0 {}\n", max_id + 1).as_bytes());
    out.extend_from_slice(b"0000000000 65535 f \n");
    for id in 1..=max_id {
        let (_, generation, kind) = entries.get(&id).copied().unwrap_or((0, 65535, b'f'));
        if kind == b'n' {
            let offset = offsets.get(&id).copied().unwrap_or(0);
            out.extend_from_slice(
                format!("{offset:010} {generation:05} n \n").as_bytes(),
            );
        } else {
            out.extend_from_slice(b"0000000000 65535 f \n");
        }
    }
    out.extend_from_slice(b"trailer\n");
    out.extend_from_slice(trailer);
    out.extend_from_slice(format!("startxref\n{xref_start}\n%%EOF").as_bytes());
    Ok(out)
}

fn validate_page(page: usize, pages: usize) -> Result<(), Error> {
    if page == 0 || page > pages {
        return Err(Error::InvalidPage { page, pages });
    }
    Ok(())
}

fn destination_object(
    destination: &Destination,
    page_ids: &[ObjectId],
    page_heights: &[f64],
) -> Result<Object, Error> {
    let (page, x, y, fit) = match *destination {
        Destination::Page(page) => (page, 0, 0, true),
        Destination::Position { page, x, y } => (page, x, y, false),
    };
    validate_page(page, page_ids.len())?;
    let mut items = vec![object::reference(page_ids[page - 1])];
    if fit {
        items.push(object::name("Fit"));
    } else {
        items.push(object::name("XYZ"));
        items.push(object::number(sp_to_bp(x)));
        items.push(object::number(page_heights[page - 1] - sp_to_bp(y)));
        items.push(Object::Null);
    }
    Ok(object::array(items))
}

fn link_rect(rect: [i32; 4], page_height: f64) -> Object {
    let x0 = sp_to_bp(rect[0].min(rect[2]));
    let x1 = sp_to_bp(rect[0].max(rect[2]));
    let top = sp_to_bp(rect[1].min(rect[3]));
    let bottom = sp_to_bp(rect[1].max(rect[3]));
    object::array(vec![
        object::number(x0),
        object::number(page_height - bottom),
        object::number(x1),
        object::number(page_height - top),
    ])
}

fn add_annotations(
    doc: &mut Document,
    options: &WriteOptions,
    page_ids: &[ObjectId],
    page_heights: &[f64],
) -> Result<(), Error> {
    if options.annotations.is_empty() {
        return Ok(());
    }
    let mut annots: Vec<Vec<ObjectId>> = vec![Vec::new(); page_ids.len()];
    for annotation in &options.annotations {
        validate_page(annotation.page, page_ids.len())?;
        let height = page_heights[annotation.page - 1];
        let mut dict = Dictionary::new();
        dict.set("Type", object::name("Annot"));
        dict.set("Subtype", object::name("Link"));
        dict.set("Rect", link_rect(annotation.rect, height));
        dict.set(
            "Border",
            object::array(
                annotation
                    .border
                    .unwrap_or([0.0, 0.0, 0.0])
                    .into_iter()
                    .map(object::number)
                    .collect(),
            ),
        );
        dict.set("F", object::number(4.0));
        match &annotation.target {
            LinkTarget::Uri(uri) => {
                let mut action = Dictionary::new();
                action.set("S", object::name("URI"));
                action.set("URI", object::uri_string(uri));
                dict.set("A", object::dictionary(action));
            }
            LinkTarget::Destination(destination) => {
                dict.set(
                    "Dest",
                    destination_object(destination, page_ids, page_heights)?,
                );
            }
        }
        let id = object::add_object(doc, Object::Dictionary(dict))?;
        annots[annotation.page - 1].push(id);
    }
    for (index, ids) in annots.iter().enumerate() {
        if ids.is_empty() {
            continue;
        }
        let object = doc
            .get_object_mut(page_ids[index])
            .map_err(|_| Error::Format)?;
        let page = object.as_dict_mut().map_err(|_| Error::Format)?;
        page.set(
            "Annots",
            object::array(ids.iter().map(|&id| object::reference(id)).collect()),
        );
    }
    Ok(())
}

fn add_outlines(
    doc: &mut Document,
    entries: &[OutlineEntry],
    page_ids: &[ObjectId],
    page_heights: &[f64],
) -> Result<ObjectId, Error> {
    let outlines_id = object::add_object(doc, Object::Dictionary(Dictionary::new()))?;
    let mut total = 0usize;
    let ids = add_outline_items(
        doc,
        entries,
        outlines_id,
        page_ids,
        page_heights,
        &mut total,
    )?;
    let (Some(&first), Some(&last)) = (ids.first(), ids.last()) else {
        return Ok(outlines_id);
    };
    let object = doc
        .get_object_mut(outlines_id)
        .map_err(|_| Error::Format)?;
    let root = object.as_dict_mut().map_err(|_| Error::Format)?;
    root.set("Type", object::name("Outlines"));
    root.set("First", object::reference(first));
    root.set("Last", object::reference(last));
    root.set("Count", object::number(total as f64));
    Ok(outlines_id)
}

fn add_outline_items(
    doc: &mut Document,
    entries: &[OutlineEntry],
    parent: ObjectId,
    page_ids: &[ObjectId],
    page_heights: &[f64],
    total: &mut usize,
) -> Result<Vec<ObjectId>, Error> {
    let mut ids = Vec::with_capacity(entries.len());
    for entry in entries {
        let destination = destination_object(&entry.destination, page_ids, page_heights)?;
        let mut dict = Dictionary::new();
        dict.set("Title", object::text_string(&entry.title));
        dict.set("Parent", object::reference(parent));
        dict.set("Dest", destination);
        let id = object::add_object(doc, Object::Dictionary(dict))?;
        ids.push(id);
        *total += 1;
        let mut descendants = 0usize;
        let children = add_outline_items(
            doc,
            &entry.children,
            id,
            page_ids,
            page_heights,
            &mut descendants,
        )?;
        if let (Some(&first), Some(&last)) = (children.first(), children.last()) {
            let object = doc.get_object_mut(id).map_err(|_| Error::Format)?;
            let item = object.as_dict_mut().map_err(|_| Error::Format)?;
            item.set("First", object::reference(first));
            item.set("Last", object::reference(last));
            item.set("Count", object::number(descendants as f64));
            *total += descendants;
        }
    }
    for (index, &id) in ids.iter().enumerate() {
        let previous = index.checked_sub(1).map(|before| ids[before]);
        let next = ids.get(index + 1).copied();
        if previous.is_none() && next.is_none() {
            continue;
        }
        let object = doc.get_object_mut(id).map_err(|_| Error::Format)?;
        let item = object.as_dict_mut().map_err(|_| Error::Format)?;
        if let Some(previous) = previous {
            item.set("Prev", object::reference(previous));
        }
        if let Some(next) = next {
            item.set("Next", object::reference(next));
        }
    }
    Ok(ids)
}

fn format_decimal(value: f64, digits: usize) -> String {
    if !value.is_finite() {
        return "0".to_string();
    }
    let mut text = format!("{value:.digits$}");
    if text.contains('.') {
        while text.ends_with('0') {
            text.pop();
        }
        if text.ends_with('.') {
            text.pop();
        }
    }
    if text == "-0" || text.is_empty() {
        "0".to_string()
    } else {
        text
    }
}

fn format_number(value: f64) -> String {
    format_decimal(value, 6)
}

fn round_decimal(value: f64, digits: i32) -> f64 {
    if !value.is_finite() {
        return 0.0;
    }
    let scale = 10f64.powi(digits);
    let rounded = (value * scale).round() / scale;
    if rounded == 0.0 {
        0.0
    } else {
        rounded
    }
}

/// Conjugate a top-down scene matrix into PDF's bottom-up page coordinates.
///
/// The scene draws y downwards from the page's top edge while PDF content
/// draws y upwards from its bottom; `height` is that page height in big
/// points.  A transform written in the scene's space becomes
/// `F * m * F` where `F` is the vertical reflection about `height / 2`.
fn flip_matrix(matrix: [f64; 6], height: f64) -> [f64; 6] {
    let [a, b, c, d, e, f] = matrix;
    [a, -b, -c, d, c * height + e, height * (1.0 - d) - f]
}

/// Put the reflection in front of a matrix that maps a local space (such as
/// an image's unit square) into the top-down scene.
fn flip_in_front(matrix: [f64; 6], height: f64) -> [f64; 6] {
    let [a, b, c, d, e, f] = matrix;
    [a, -b, c, -d, e, height - f]
}

fn matrix_string(matrix: [f64; 6]) -> String {
    format!(
        "{} {} {} {} {} {}",
        format_number(matrix[0]),
        format_number(matrix[1]),
        format_number(matrix[2]),
        format_number(matrix[3]),
        format_number(matrix[4]),
        format_number(matrix[5])
    )
}

fn colour_component(byte: u8) -> String {
    let value = f64::from(byte) / 255.0;
    for digits in 0..=3u32 {
        let scale = 10f64.powi(i32::try_from(digits).unwrap_or(3));
        let rounded = (value * scale).round() / scale;
        if (rounded * 255.0).round().clamp(0.0, 255.0) as u8 == byte {
            return format_number(rounded);
        }
    }
    format_number(value)
}

fn colour_op(colour: Colour, stroke: bool) -> String {
    match colour {
        Colour::Gray(g) => format!(
            "{} {}\n",
            colour_component(g),
            if stroke { "G" } else { "g" }
        ),
        Colour::Rgb(r, g, b) => format!(
            "{} {} {} {}\n",
            colour_component(r),
            colour_component(g),
            colour_component(b),
            if stroke { "RG" } else { "rg" }
        ),
    }
}

fn rgb_components(colour: Colour) -> [f64; 3] {
    match colour {
        Colour::Gray(g) => {
            let value = f64::from(g) / 255.0;
            [value, value, value]
        }
        Colour::Rgb(r, g, b) => [
            f64::from(r) / 255.0,
            f64::from(g) / 255.0,
            f64::from(b) / 255.0,
        ],
    }
}

fn colour_array(colour: Colour) -> Object {
    object::array(
        rgb_components(colour)
            .into_iter()
            .map(object::number)
            .collect(),
    )
}

fn path_string(start: &Point, segments: &[Segment], height: f64) -> String {
    let mut out = String::new();
    out.push_str(&format!(
        "{} {} m\n",
        format_number(sp_to_bp(start.x)),
        format_number(height - sp_to_bp(start.y))
    ));
    for segment in segments {
        match *segment {
            Segment::Move(to) => out.push_str(&format!(
                "{} {} m\n",
                format_number(sp_to_bp(to.x)),
                format_number(height - sp_to_bp(to.y))
            )),
            Segment::Line(to) => out.push_str(&format!(
                "{} {} l\n",
                format_number(sp_to_bp(to.x)),
                format_number(height - sp_to_bp(to.y))
            )),
            Segment::Cubic {
                control1,
                control2,
                to,
            } => out.push_str(&format!(
                "{} {} {} {} {} {} c\n",
                format_number(sp_to_bp(control1.x)),
                format_number(height - sp_to_bp(control1.y)),
                format_number(sp_to_bp(control2.x)),
                format_number(height - sp_to_bp(control2.y)),
                format_number(sp_to_bp(to.x)),
                format_number(height - sp_to_bp(to.y))
            )),
            Segment::Close => out.push_str("h\n"),
        }
    }
    out
}

#[derive(Clone, Copy, Debug)]
struct BBox {
    x0: f64,
    y0: f64,
    x1: f64,
    y1: f64,
}

impl BBox {
    fn new(x0: f64, y0: f64, x1: f64, y1: f64) -> BBox {
        BBox {
            x0: x0.min(x1),
            y0: y0.min(y1),
            x1: x0.max(x1),
            y1: y0.max(y1),
        }
    }

    fn include_point(&mut self, x: f64, y: f64) {
        self.x0 = self.x0.min(x);
        self.y0 = self.y0.min(y);
        self.x1 = self.x1.max(x);
        self.y1 = self.y1.max(y);
    }

    fn expand(self, pad: f64) -> BBox {
        BBox {
            x0: self.x0 - pad,
            y0: self.y0 - pad,
            x1: self.x1 + pad,
            y1: self.y1 + pad,
        }
    }

    fn flipped(self, height: f64) -> BBox {
        BBox {
            x0: self.x0,
            y0: height - self.y1,
            x1: self.x1,
            y1: height - self.y0,
        }
    }

    fn transformed(self, matrix: [f64; 6]) -> BBox {
        let at = |x: f64, y: f64| {
            (
                matrix[0] * x + matrix[2] * y + matrix[4],
                matrix[1] * x + matrix[3] * y + matrix[5],
            )
        };
        let mut out = BBox::new(0.0, 0.0, 0.0, 0.0);
        for (x, y) in [
            (self.x0, self.y0),
            (self.x0, self.y1),
            (self.x1, self.y0),
            (self.x1, self.y1),
        ] {
            let (tx, ty) = at(x, y);
            out.include_point(tx, ty);
        }
        out
    }

    fn value(self) -> Object {
        object::array(vec![
            object::number(self.x0),
            object::number(self.y0),
            object::number(self.x1),
            object::number(self.y1),
        ])
    }
}

struct Bounds {
    bbox: Option<BBox>,
}

impl Bounds {
    fn new() -> Bounds {
        Bounds { bbox: None }
    }

    fn include(&mut self, other: BBox) {
        match &mut self.bbox {
            Some(current) => {
                current.include_point(other.x0, other.y0);
                current.include_point(other.x1, other.y1);
            }
            None => self.bbox = Some(other),
        }
    }

    fn include_point(&mut self, x: f64, y: f64) {
        match &mut self.bbox {
            Some(current) => current.include_point(x, y),
            None => self.bbox = Some(BBox::new(x, y, x, y)),
        }
    }
}

fn path_bounds_bp(start: &Point, segments: &[Segment], height: f64) -> BBox {
    let mut bounds = Bounds::new();
    bounds.include_point(sp_to_bp(start.x), height - sp_to_bp(start.y));
    for segment in segments {
        match *segment {
            Segment::Move(p) | Segment::Line(p) => {
                bounds.include_point(sp_to_bp(p.x), height - sp_to_bp(p.y));
            }
            Segment::Cubic {
                control1,
                control2,
                to,
            } => {
                bounds.include_point(sp_to_bp(control1.x), height - sp_to_bp(control1.y));
                bounds.include_point(sp_to_bp(control2.x), height - sp_to_bp(control2.y));
                bounds.include_point(sp_to_bp(to.x), height - sp_to_bp(to.y));
            }
            Segment::Close => {}
        }
    }
    bounds.bbox.unwrap_or(BBox::new(0.0, 0.0, 0.0, 0.0))
}

#[derive(Clone, Debug, PartialEq)]
struct ExtGStateSpec {
    alpha: Option<f64>,
    blend: Option<String>,
    smask: Option<ObjectId>,
}

impl ExtGStateSpec {
    fn new(alpha: Option<f64>, blend: Option<String>, smask: Option<ObjectId>) -> ExtGStateSpec {
        ExtGStateSpec {
            alpha,
            blend,
            smask,
        }
    }

    fn empty(&self) -> bool {
        self.alpha.is_none() && self.blend.is_none() && self.smask.is_none()
    }

    fn value(&self) -> Object {
        let mut dict = Dictionary::new();
        dict.set("Type", object::name("ExtGState"));
        if let Some(alpha) = self.alpha {
            dict.set("ca", object::number(alpha));
            dict.set("CA", object::number(alpha));
        }
        if let Some(blend) = &self.blend {
            let blend_name = blend.strip_prefix('/').unwrap_or(blend);
            if !blend_name.is_empty() {
                dict.set("BM", object::name(blend_name));
            }
        }
        if let Some(smask) = self.smask {
            let mut mask = Dictionary::new();
            mask.set("Type", object::name("Mask"));
            mask.set("S", object::name("Luminosity"));
            mask.set("G", object::reference(smask));
            mask.set(
                "BC",
                object::array(vec![
                    object::number(0.0),
                    object::number(0.0),
                    object::number(0.0),
                ]),
            );
            dict.set("SMask", object::dictionary(mask));
        }
        object::dictionary(dict)
    }
}

struct Content {
    data: String,
    extgstates: Vec<(String, ExtGStateSpec)>,
    fonts: Vec<(String, ObjectId)>,
    xobjects: Vec<(String, ObjectId)>,
    patterns: Vec<(String, ObjectId)>,
    shadings: Vec<(String, Dictionary)>,
    bbox: Bounds,
    open_clips: usize,
}

impl Content {
    fn new() -> Content {
        Content {
            data: String::new(),
            extgstates: Vec::new(),
            fonts: Vec::new(),
            xobjects: Vec::new(),
            patterns: Vec::new(),
            shadings: Vec::new(),
            bbox: Bounds::new(),
            open_clips: 0,
        }
    }

    fn emit(&mut self, text: &str) {
        self.data.push_str(text);
    }

    fn add_extgstate(&mut self, spec: ExtGStateSpec) -> Option<String> {
        if spec.empty() {
            return None;
        }
        if let Some((name, _)) = self.extgstates.iter().find(|(_, known)| known == &spec) {
            return Some(name.clone());
        }
        let name = format!("GS{}", self.extgstates.len() + 1);
        self.extgstates.push((name.clone(), spec));
        Some(name)
    }

    fn add_font(&mut self, name: &str, id: ObjectId) {
        if !self.fonts.iter().any(|(known, _)| known == name) {
            self.fonts.push((name.to_string(), id));
        }
    }

    fn add_xobject(&mut self, id: ObjectId) -> String {
        let name = format!("X{}", self.xobjects.len() + 1);
        self.xobjects.push((name.clone(), id));
        name
    }

    fn add_pattern(&mut self, id: ObjectId) -> String {
        let name = format!("P{}", self.patterns.len() + 1);
        self.patterns.push((name.clone(), id));
        name
    }

    fn add_shading(&mut self, dict: Dictionary) -> String {
        let name = format!("Sh{}", self.shadings.len() + 1);
        self.shadings.push((name.clone(), dict));
        name
    }

    fn include_bbox(&mut self, bbox: BBox) {
        self.bbox.include(bbox);
    }

    fn close_clips(&mut self) {
        while self.open_clips > 0 {
            self.emit("Q\n");
            self.open_clips -= 1;
        }
    }

    fn resources_value(&self) -> Object {
        let mut resources = Dictionary::new();
        if !self.extgstates.is_empty() {
            let mut states = Dictionary::new();
            for (name, spec) in &self.extgstates {
                states.set(name.as_str(), spec.value());
            }
            resources.set("ExtGState", object::dictionary(states));
        }
        if !self.fonts.is_empty() {
            let mut fonts = Dictionary::new();
            for (name, id) in &self.fonts {
                fonts.set(name.as_str(), object::reference(*id));
            }
            resources.set("Font", object::dictionary(fonts));
        }
        if !self.xobjects.is_empty() {
            let mut objects = Dictionary::new();
            for (name, id) in &self.xobjects {
                objects.set(name.as_str(), object::reference(*id));
            }
            resources.set("XObject", object::dictionary(objects));
        }
        if !self.patterns.is_empty() {
            let mut patterns = Dictionary::new();
            for (name, id) in &self.patterns {
                patterns.set(name.as_str(), object::reference(*id));
            }
            resources.set("Pattern", object::dictionary(patterns));
        }
        if !self.shadings.is_empty() {
            let mut shadings = Dictionary::new();
            for (name, dict) in &self.shadings {
                shadings.set(name.as_str(), object::dictionary(dict.clone()));
            }
            resources.set("Shading", object::dictionary(shadings));
        }
        object::dictionary(resources)
    }
}

struct PageContext {
    width: f64,
    height: f64,
    masks: BTreeMap<u64, ObjectId>,
}

type TextMetrics = BTreeMap<Vec<u8>, BTreeMap<u32, f64>>;

fn collect_text_metrics(scene: &Scene) -> TextMetrics {
    let mut metrics = TextMetrics::new();
    for page in scene.pages() {
        collect_op_metrics(scene, page.ops, &mut metrics);
    }
    metrics
}

fn collect_op_metrics(scene: &Scene, ops: &[Op], metrics: &mut TextMetrics) {
    for op in ops {
        match op {
            Op::Text { font, glyphs, .. } => {
                let Some(info) = scene.font(*font) else {
                    continue;
                };
                if info.size <= 0 || info.name.as_ref() == b"nullfont" {
                    continue;
                }
                let widths = metrics.entry(info.name.to_vec()).or_default();
                for glyph in glyphs {
                    let width = f64::from(glyph.advance) * 1000.0 / f64::from(info.size);
                    widths
                        .entry(glyph.code)
                        .or_insert_with(|| font::round_width(width));
                }
            }
            Op::Mask { ops, .. } => collect_op_metrics(scene, ops, metrics),
            _ => {}
        }
    }
}

#[derive(Clone)]
struct TextFont {
    resource: String,
    object: ObjectId,
    kind: TextFontKind,
}

#[derive(Clone)]
enum TextFontKind {
    Type1 {
        widths: Arc<[f64; 256]>,
        valid: Arc<[bool; 256]>,
        ink: Arc<[Option<[f64; 4]>; 256]>,
    },
    Type0 {
        glyphs: Arc<BTreeMap<u32, Type0Glyph>>,
    },
}

#[derive(Clone, Copy)]
struct Type0Glyph {
    cid: u16,
    width: f64,
    ink: Option<[f64; 4]>,
}

impl TextFont {
    fn accepts(&self, code: u32) -> bool {
        match &self.kind {
            TextFontKind::Type1 { valid, .. } => usize::try_from(code)
                .ok()
                .and_then(|code| valid.get(code).copied())
                .unwrap_or(false),
            TextFontKind::Type0 { glyphs } => glyphs.contains_key(&code),
        }
    }

    fn width(&self, code: u32) -> f64 {
        match &self.kind {
            TextFontKind::Type1 { widths, .. } => usize::try_from(code)
                .ok()
                .and_then(|code| widths.get(code).copied())
                .unwrap_or(0.0),
            TextFontKind::Type0 { glyphs } => {
                glyphs.get(&code).map_or(0.0, |glyph| glyph.width)
            }
        }
    }

    fn ink(&self, code: u32) -> Option<[f64; 4]> {
        match &self.kind {
            TextFontKind::Type1 { ink, .. } => usize::try_from(code)
                .ok()
                .and_then(|code| ink.get(code).copied())
                .flatten(),
            TextFontKind::Type0 { glyphs } => glyphs.get(&code).and_then(|glyph| glyph.ink),
        }
    }

    fn code_string(&self, code: u32) -> Option<String> {
        match &self.kind {
            TextFontKind::Type1 { .. } => {
                u8::try_from(code).ok().map(|code| format!("<{code:02X}>"))
            }
            TextFontKind::Type0 { glyphs } => glyphs
                .get(&code)
                .map(|glyph| format!("<{:04X}>", glyph.cid)),
        }
    }
}

struct Renderer<'a> {
    doc: &'a mut Document,
    fonts: &'a dyn Fonts,
    report: &'a mut Report,
    text_metrics: &'a TextMetrics,
    text_fonts: BTreeMap<Vec<u8>, Option<TextFont>>,
    font_count: usize,
    /// Height of the page being written, in big points.
    page_height: f64,
}

impl Renderer<'_> {
    fn ensure_text_font(
        &mut self,
        scene: &Scene,
        font_id: FontId,
        font: &Font,
    ) -> Result<Option<TextFont>, Error> {
        let key = font.name.to_vec();
        if let Some(cached) = self.text_fonts.get(&key) {
            return Ok(cached.clone());
        }
        let built = if scene.code_space(font_id) == CodeSpace::GlyphId {
            self.build_type0_font(font)?
        } else {
            match self.build_type1_font(font)? {
                Some(text_font) => Some(text_font),
                None => self.build_type0_font(font)?,
            }
        };
        self.text_fonts.insert(key, built.clone());
        Ok(built)
    }

    fn build_type1_font(&mut self, font: &Font) -> Result<Option<TextFont>, Error> {
        let fonts = self.fonts;
        let Some(program) = fonts.type1_program(font) else {
            return Ok(None);
        };
        let empty = BTreeMap::new();
        let tfm_widths = self
            .text_metrics
            .get(font.name.as_ref())
            .unwrap_or(&empty);
        let metric_width = |code: u32| fonts.type1_width(font, code);
        let Some(face) = font::Face::new(program, tfm_widths, &metric_width, &font.name)
        else {
            return Ok(None);
        };
        let font::Face {
            mut program,
            base_name,
            bbox,
            italic_angle,
            ascent,
            descent,
            cap_height,
            first_char,
            last_char,
            widths,
            valid,
            ink,
            encoding,
            units_per_em,
        } = face;
        let transform = fonts.type1_transform(font);
        let base_name = match transform {
            Some((slant, extend)) => font::fake_font_name(&base_name, slant, extend),
            None => base_name,
        };
        let mut file_dict = Dictionary::new();
        file_dict.set("Length1", object::number(program.length1 as f64));
        file_dict.set("Length2", object::number(program.length2 as f64));
        file_dict.set("Length3", object::number(program.length3 as f64));
        let font_file_id = object::add_stream(
            self.doc,
            file_dict,
            std::mem::take(&mut program.data),
        )?;
        let widths_array: Vec<Object> = (usize::from(first_char)..=usize::from(last_char))
            .map(|code| object::number(widths[code]))
            .collect();
        let mut differences = Vec::new();
        let mut previous: Option<u8> = None;
        for code in 0..=255u8 {
            let index = usize::from(code);
            if !valid[index] {
                continue;
            }
            let Some(name) = encoding[index].as_deref() else {
                continue;
            };
            if previous.map_or(true, |last| last.wrapping_add(1) != code) {
                differences.push(object::number(f64::from(code)));
            }
            differences.push(object::name_bytes(name));
            previous = Some(code);
        }
        let mut encoding_dict = Dictionary::new();
        encoding_dict.set("Type", object::name("Encoding"));
        encoding_dict.set("BaseEncoding", object::name("StandardEncoding"));
        encoding_dict.set("Differences", object::array(differences));
        let mut descriptor = Dictionary::new();
        descriptor.set("Type", object::name("FontDescriptor"));
        descriptor.set("FontName", object::name(&base_name));
        descriptor.set("Flags", object::number(4.0));
        descriptor.set(
            "FontBBox",
            object::array(bbox.into_iter().map(object::number).collect()),
        );
        descriptor.set("ItalicAngle", object::number(italic_angle));
        descriptor.set("Ascent", object::number(ascent));
        descriptor.set("Descent", object::number(descent));
        descriptor.set("CapHeight", object::number(cap_height));
        descriptor.set("StemV", object::number(80.0));
        descriptor.set("FontFile", object::reference(font_file_id));
        let descriptor_id = object::add_object(self.doc, Object::Dictionary(descriptor))?;
        let mut font_dict = Dictionary::new();
        font_dict.set("Type", object::name("Font"));
        font_dict.set("Subtype", object::name("Type1"));
        font_dict.set("BaseFont", object::name(&base_name));
        font_dict.set("FirstChar", object::number(f64::from(first_char)));
        font_dict.set("LastChar", object::number(f64::from(last_char)));
        font_dict.set("Widths", object::array(widths_array));
        font_dict.set("Encoding", object::dictionary(encoding_dict));
        font_dict.set("FontDescriptor", object::reference(descriptor_id));
        if transform.is_some() || units_per_em != 1000 {
            let scale = 1.0 / f64::from(units_per_em);
            let (slant, extend) = transform.unwrap_or((0.0, 1.0));
            font_dict.set(
                "FontMatrix",
                object::array(vec![
                    object::number(scale * extend),
                    object::number(0.0),
                    object::number(scale * slant * extend),
                    object::number(scale),
                    object::number(0.0),
                    object::number(0.0),
                ]),
            );
        }
        let font_object_id = object::add_object(self.doc, Object::Dictionary(font_dict))?;
        self.font_count += 1;
        Ok(Some(TextFont {
            resource: format!("F{}", self.font_count),
            object: font_object_id,
            kind: TextFontKind::Type1 {
                widths: Arc::new(widths),
                valid: Arc::new(valid),
                ink: Arc::new(ink),
            },
        }))
    }

    fn build_type0_font(&mut self, font: &Font) -> Result<Option<TextFont>, Error> {
        let fonts = self.fonts;
        let Some(program) = fonts.open_type_program(font) else {
            return Ok(None);
        };
        let Some(meta) = opentype::OpenTypeMeta::parse(program.data, &font.name) else {
            return Ok(None);
        };
        if !meta.allows_embedding {
            return Ok(None);
        }
        let empty = BTreeMap::new();
        let used = self
            .text_metrics
            .get(font.name.as_ref())
            .unwrap_or(&empty);
        let mut glyphs = BTreeMap::new();
        let mut cid_widths: BTreeMap<u16, f64> = BTreeMap::new();
        let mut cid_names: BTreeMap<u16, String> = BTreeMap::new();
        for (&code, &width) in used {
            let Some(cid) = fonts.open_type_glyph_id(font, code) else {
                continue;
            };
            let width = font::round_width(width);
            glyphs.insert(
                code,
                Type0Glyph {
                    cid,
                    width,
                    ink: Some([0.0, meta.descent, width, meta.ascent]),
                },
            );
            cid_widths.entry(cid).or_insert(width);
            if let Some(name) = fonts.open_type_glyph_name(font, cid) {
                if let Some(text) = font::glyph_unicode_text(name) {
                    cid_names.entry(cid).or_insert(text);
                }
            }
        }
        if glyphs.is_empty() {
            return Ok(None);
        }
        let used_glyphs: BTreeSet<u16> = glyphs.values().map(|glyph| glyph.cid).collect();
        let (program_bytes, base_name) = match opentype::subset(program.data, &meta, &used_glyphs) {
            Some(subset) => (subset.data, subset.base_name),
            None => (program.data.to_vec(), meta.base_name.clone()),
        };
        let (file_key, file_subtype) = match meta.flavor {
            opentype::OpenTypeFlavor::Cff => ("FontFile3", Some("OpenType")),
            opentype::OpenTypeFlavor::TrueType => ("FontFile2", None),
        };
        let mut file_dict = Dictionary::new();
        if let Some(subtype) = file_subtype {
            file_dict.set("Subtype", object::name(subtype));
        }
        let font_file_id = object::add_stream(self.doc, file_dict, program_bytes)?;
        let mut descriptor = Dictionary::new();
        descriptor.set("Type", object::name("FontDescriptor"));
        descriptor.set("FontName", object::name(&base_name));
        descriptor.set("Flags", object::number(4.0));
        descriptor.set(
            "FontBBox",
            object::array(meta.bbox.into_iter().map(object::number).collect()),
        );
        descriptor.set("ItalicAngle", object::number(0.0));
        descriptor.set("Ascent", object::number(meta.ascent));
        descriptor.set("Descent", object::number(meta.descent));
        descriptor.set("CapHeight", object::number(meta.cap_height));
        descriptor.set("StemV", object::number(80.0));
        descriptor.set(file_key, object::reference(font_file_id));
        let descriptor_id = object::add_object(self.doc, Object::Dictionary(descriptor))?;
        let mut widths_array = Vec::new();
        let cids: Vec<(u16, f64)> = cid_widths.into_iter().collect();
        let mut index = 0;
        while index < cids.len() {
            let start = cids[index].0;
            let mut run = vec![object::number(cids[index].1)];
            let mut next = index + 1;
            while next < cids.len()
                && u32::from(cids[next].0) == u32::from(cids[next - 1].0) + 1
            {
                run.push(object::number(cids[next].1));
                next += 1;
            }
            widths_array.push(object::number(f64::from(start)));
            widths_array.push(object::array(run));
            index = next;
        }
        let mut system = Dictionary::new();
        system.set("Registry", object::string("Adobe"));
        system.set("Ordering", object::string("Identity"));
        system.set("Supplement", object::number(0.0));
        let mut cid_font = Dictionary::new();
        cid_font.set("Type", object::name("Font"));
        cid_font.set(
            "Subtype",
            object::name(match meta.flavor {
                opentype::OpenTypeFlavor::Cff => "CIDFontType0",
                opentype::OpenTypeFlavor::TrueType => "CIDFontType2",
            }),
        );
        cid_font.set("BaseFont", object::name(&base_name));
        cid_font.set("CIDSystemInfo", object::dictionary(system));
        cid_font.set("FontDescriptor", object::reference(descriptor_id));
        cid_font.set("DW", object::number(1000.0));
        cid_font.set("W", object::array(widths_array));
        if meta.flavor == opentype::OpenTypeFlavor::TrueType {
            cid_font.set("CIDToGIDMap", object::name("Identity"));
        }
        let cid_font_id = object::add_object(self.doc, Object::Dictionary(cid_font))?;
        let mut font_dict = Dictionary::new();
        font_dict.set("Type", object::name("Font"));
        font_dict.set("Subtype", object::name("Type0"));
        font_dict.set("BaseFont", object::name(&base_name));
        font_dict.set("Encoding", object::name("Identity-H"));
        font_dict.set(
            "DescendantFonts",
            object::array(vec![object::reference(cid_font_id)]),
        );
        if !cid_names.is_empty() {
            let entries: Vec<(u32, String)> = cid_names
                .into_iter()
                .map(|(cid, text)| (u32::from(cid), text))
                .collect();
            let cmap_id = object::add_stream(
                self.doc,
                Dictionary::new(),
                opentype::to_unicode_cmap(&entries, 2),
            )?;
            font_dict.set("ToUnicode", object::reference(cmap_id));
        }
        let font_object_id = object::add_object(self.doc, Object::Dictionary(font_dict))?;
        self.font_count += 1;
        Ok(Some(TextFont {
            resource: format!("F{}", self.font_count),
            object: font_object_id,
            kind: TextFontKind::Type0 {
                glyphs: Arc::new(glyphs),
            },
        }))
    }

    fn render_ops(
        &mut self,
        scene: &Scene,
        ops: &[Op],
        content: &mut Content,
        context: &mut PageContext,
    ) -> Result<(), Error> {
        let mut at = 0;
        while at < ops.len() {
            match &ops[at] {
                Op::Rect { .. } => {
                    self.draw_rect(content, &ops[at]);
                }
                Op::Path { .. } => {
                    self.draw_path(content, context, &ops[at])?;
                }
                Op::Text { .. } => {
                    self.draw_text(scene, content, &ops[at])?;
                }
                Op::Image { .. } => {
                    self.draw_image(content, &ops[at])?;
                }
                Op::Clip {
                    start,
                    segments,
                    even_odd,
                    ..
                } => {
                    content.emit("q\n");
                    content.emit(&path_string(start, segments, self.page_height));
                    content.emit(if *even_odd { "W* n\n" } else { "W n\n" });
                    content.open_clips += 1;
                }
                Op::Unclip { .. } => {
                    if content.open_clips > 0 {
                        content.emit("Q\n");
                        content.open_clips -= 1;
                    }
                }
                Op::Mask {
                    id,
                    shapes,
                    ops: boxed,
                    matrix,
                    ..
                } => {
                    self.define_mask(scene, *id, shapes, boxed, *matrix, context)?;
                }
                Op::Group {
                    opacity, matrix, ..
                } => {
                    let (end, body) = group_body(ops, at);
                    self.draw_group(scene, body, *opacity, *matrix, content, context)?;
                    if end >= ops.len() {
                        at = ops.len();
                        continue;
                    }
                    at = end;
                }
                Op::EndGroup { .. } => {}
                Op::PageBreak { .. } => {}
            }
            at += 1;
        }
        Ok(())
    }

    fn draw_rect(&mut self, content: &mut Content, op: &Op) {
        let Op::Rect {
            x,
            y,
            width,
            height,
            colour,
            turn,
            opacity,
            ..
        } = op
        else {
            return;
        };
        let (x, y, width, height, colour, opacity) =
            (*x, *y, *width, *height, *colour, *opacity);
        let turn = turn.as_deref();
        content.emit("q\n");
        let alpha = if (opacity - 1.0).abs() > 1e-9 {
            Some(opacity)
        } else {
            None
        };
        if let Some(gs) = content.add_extgstate(ExtGStateSpec::new(alpha, None, None)) {
            content.emit(&format!("/{gs} gs\n"));
        }
        let flipped_turn = turn.map(|matrix| flip_matrix(*matrix, self.page_height));
        if let Some(matrix) = flipped_turn {
            content.emit(&format!("{} cm\n", matrix_string(matrix)));
        }
        content.emit(&colour_op(colour, false));
        let x_bp = sp_to_bp(x);
        let y_bp = sp_to_bp(y);
        let width_bp = sp_to_bp(width);
        let height_bp = sp_to_bp(height);
        let bottom_bp = self.page_height - y_bp - height_bp;
        content.emit(&format!(
            "{} {} {} {} re\nf\nQ\n",
            format_number(x_bp),
            format_number(bottom_bp),
            format_number(width_bp),
            format_number(height_bp)
        ));
        let mut bbox = BBox::new(x_bp, bottom_bp, x_bp + width_bp, bottom_bp + height_bp);
        if let Some(matrix) = flipped_turn {
            bbox = bbox.transformed(matrix);
        }
        content.include_bbox(bbox);
    }

    fn draw_path(
        &mut self,
        content: &mut Content,
        context: &PageContext,
        op: &Op,
    ) -> Result<(), Error> {
        let Op::Path {
            start,
            segments,
            paint,
            colour,
            width,
            dash,
            join,
            cap,
            miter,
            opacity,
            shading,
            tiling,
            blend,
            mask,
            ..
        } = op
        else {
            return Ok(());
        };
        let smask = match mask {
            Some(id) => Some(*context.masks.get(id).ok_or(Error::UnknownMask { id: *id })?),
            None => None,
        };
        let alpha = if (opacity - 1.0).abs() > 1e-9 {
            Some(*opacity)
        } else {
            None
        };
        let gs = content.add_extgstate(ExtGStateSpec::new(alpha, blend.clone(), smask));
        let path = path_string(start, segments, self.page_height);
        let bounds = path_bounds_bp(start, segments, self.page_height);
        match paint {
            Paint::Fill | Paint::Eofill => {
                let fill_op = if *paint == Paint::Eofill { "f*" } else { "f" };
                if let Some(tiling) = tiling {
                    let pattern_id = self.tiling_pattern(tiling, context.height)?;
                    let name = content.add_pattern(pattern_id);
                    content.emit("q\n");
                    if let Some(gs) = &gs {
                        content.emit(&format!("/{gs} gs\n"));
                    }
                    content.emit("/Pattern cs\n");
                    content.emit(&format!("/{name} scn\n"));
                    content.emit(&path);
                    content.emit(fill_op);
                    content.emit("\nQ\n");
                    content.include_bbox(bounds);
                } else if let Some(shading) = shading {
                    let shading: &Shading = shading;
                    let shading_name =
                        content.add_shading(shading_dict(shading, self.page_height)?);
                    content.emit("q\n");
                    if let Some(gs) = &gs {
                        content.emit(&format!("/{gs} gs\n"));
                    }
                    content.emit(&path);
                    content.emit(if *paint == Paint::Eofill {
                        "W* n\n"
                    } else {
                        "W n\n"
                    });
                    if let Shading::Radial {
                        affine: Some(matrix),
                        ..
                    } = shading
                    {
                        content.emit(&format!(
                            "{} cm\n",
                            matrix_string(flip_matrix(**matrix, self.page_height))
                        ));
                    }
                    content.emit(&format!("/{shading_name} sh\nQ\n"));
                    content.include_bbox(bounds);
                    self.report.shadings += 1;
                } else {
                    content.emit("q\n");
                    if let Some(gs) = &gs {
                        content.emit(&format!("/{gs} gs\n"));
                    }
                    content.emit(&colour_op(*colour, false));
                    content.emit(&path);
                    content.emit(fill_op);
                    content.emit("\nQ\n");
                    content.include_bbox(bounds);
                }
            }
            Paint::Stroke => {
                content.emit("q\n");
                if let Some(gs) = &gs {
                    content.emit(&format!("/{gs} gs\n"));
                }
                content.emit(&colour_op(*colour, true));
                content.emit(&format!(
                    "{} w\n{} J\n{} j\n{} M\n",
                    format_number(sp_to_bp(*width).max(0.0)),
                    (*cap).min(2),
                    (*join).min(2),
                    format_number(*miter)
                ));
                if dash.is_empty() {
                    content.emit("[] 0 d\n");
                } else {
                    let dashes: Vec<String> = dash
                        .iter()
                        .map(|&value| format_number(sp_to_bp(value)))
                        .collect();
                    content.emit(&format!("[{}] 0 d\n", dashes.join(" ")));
                }
                content.emit(&path);
                content.emit("S\nQ\n");
                let pad = if *width > 0 {
                    sp_to_bp(*width) * miter.max(1.0) / 2.0
                } else {
                    0.0
                };
                content.include_bbox(bounds.expand(pad));
            }
        }
        Ok(())
    }

    fn draw_text(&mut self, scene: &Scene, content: &mut Content, op: &Op) -> Result<(), Error> {
        let Op::Text {
            x,
            y,
            font,
            glyphs,
            matrix,
            colour,
            opacity,
            ..
        } = op
        else {
            return Ok(());
        };
        let known = scene.font(*font);
        let embedded = match known {
            Some(font_info)
                if font_info.size > 0
                    && font_info.name.as_ref() != b"nullfont"
                    && !glyphs.is_empty() =>
            {
                let size = font_info.size;
                match self.ensure_text_font(scene, *font, font_info)? {
                    Some(text_font)
                        if glyphs.iter().all(|glyph| text_font.accepts(glyph.code)) =>
                    {
                        Some((text_font, size))
                    }
                    _ => None,
                }
            }
            _ => None,
        };
        let alpha = if (opacity - 1.0).abs() > 1e-9 {
            Some(*opacity)
        } else {
            None
        };
        let gs = content.add_extgstate(ExtGStateSpec::new(alpha, None, None));
        content.emit("q\n");
        if let Some(gs) = &gs {
            content.emit(&format!("/{gs} gs\n"));
        }
        let matrix = matrix.as_deref().copied();
        if let Some(matrix) = matrix {
            content.emit(&format!(
                "{} cm\n",
                matrix_string(flip_matrix(matrix, self.page_height))
            ));
        }
        content.emit(&colour_op(*colour, false));
        let mut bounds = Bounds::new();
        if let Some((text_font, size)) = embedded {
            self.draw_embedded_text(
                content,
                &text_font,
                *x,
                *y,
                glyphs,
                matrix,
                &mut bounds,
                size,
                self.page_height,
            );
        } else {
            self.draw_outline_text(
                content,
                known,
                *font,
                *x,
                *y,
                glyphs,
                matrix,
                &mut bounds,
                self.page_height,
            )?;
        }
        content.emit("Q\n");
        if let Some(bbox) = bounds.bbox {
            content.include_bbox(bbox);
        }
        Ok(())
    }

    #[allow(clippy::too_many_arguments)]
    #[allow(clippy::too_many_arguments)]
    fn draw_outline_text(
        &mut self,
        content: &mut Content,
        known: Option<&Font>,
        font: FontId,
        x: i32,
        y: i32,
        glyphs: &[PlacedGlyph],
        matrix: Option<[f64; 6]>,
        bounds: &mut Bounds,
        page_height: f64,
    ) -> Result<(), Error> {
        let mut at = x;
        for glyph in glyphs {
            let outline = match known {
                Some(font_info)
                    if font_info.size != 0 && font_info.name.as_ref() != b"nullfont" =>
                {
                    self.fonts
                        .outline(font_info, glyph.code)
                        .ok_or(Error::NoOutline {
                            font,
                            code: glyph.code,
                        })?
                }
                Some(_) => Path::default(),
                None => {
                    return Err(Error::NoOutline {
                        font,
                        code: glyph.code,
                    });
                }
            };
            let pen_x = at.saturating_add(glyph.x_offset);
            let baseline = y.saturating_sub(glyph.y_offset);
            include_transformed_point(
                bounds,
                sp_to_bp(pen_x),
                sp_to_bp(baseline),
                matrix,
                page_height,
            );
            include_transformed_point(
                bounds,
                sp_to_bp(pen_x.saturating_add(glyph.advance)),
                sp_to_bp(baseline),
                matrix,
                page_height,
            );
            if !outline.segments.is_empty() {
                let mut path = String::new();
                let mut local = |px: i32, py: i32| {
                    let lx = sp_to_bp(pen_x.saturating_add(px));
                    let ly = sp_to_bp(baseline.saturating_sub(py));
                    include_transformed_point(bounds, lx, ly, matrix, page_height);
                    (lx, page_height - ly)
                };
                for segment in &outline.segments {
                    match *segment {
                        OutlineSegment::MoveTo(px, py) => {
                            let (lx, ly) = local(px, py);
                            path.push_str(&format!(
                                "{} {} m\n",
                                format_number(lx),
                                format_number(ly)
                            ));
                        }
                        OutlineSegment::LineTo(px, py) => {
                            let (lx, ly) = local(px, py);
                            path.push_str(&format!(
                                "{} {} l\n",
                                format_number(lx),
                                format_number(ly)
                            ));
                        }
                        OutlineSegment::CurveTo(ax, ay, bx, by, cx, cy) => {
                            let (ax, ay) = local(ax, ay);
                            let (bx, by) = local(bx, by);
                            let (cx, cy) = local(cx, cy);
                            path.push_str(&format!(
                                "{} {} {} {} {} {} c\n",
                                format_number(ax),
                                format_number(ay),
                                format_number(bx),
                                format_number(by),
                                format_number(cx),
                                format_number(cy)
                            ));
                        }
                        OutlineSegment::Close => path.push_str("h\n"),
                    }
                }
                content.emit(&path);
                content.emit("f\n");
            }
            at = at.saturating_add(glyph.advance);
            self.report.glyphs += 1;
        }
        Ok(())
    }

    #[allow(clippy::too_many_arguments)]
    #[allow(clippy::too_many_arguments)]
    fn draw_embedded_text(
        &mut self,
        content: &mut Content,
        text_font: &TextFont,
        x: i32,
        y: i32,
        glyphs: &[PlacedGlyph],
        matrix: Option<[f64; 6]>,
        bounds: &mut Bounds,
        font_size: i32,
        page_height: f64,
    ) {
        content.add_font(&text_font.resource, text_font.object);
        let size_bp = sp_to_bp(font_size);
        let mut at = x;
        for glyph in glyphs {
            let pen_x = at.saturating_add(glyph.x_offset);
            let baseline = y.saturating_sub(glyph.y_offset);
            include_transformed_point(
                bounds,
                sp_to_bp(pen_x),
                sp_to_bp(baseline),
                matrix,
                page_height,
            );
            include_transformed_point(
                bounds,
                sp_to_bp(pen_x.saturating_add(glyph.advance)),
                sp_to_bp(baseline),
                matrix,
                page_height,
            );
            if let Some([x0, y0, x1, y1]) = text_font.ink(glyph.code) {
                let pen_bp = sp_to_bp(pen_x);
                let base_bp = sp_to_bp(baseline);
                let left = pen_bp + x0 * size_bp / 1000.0;
                let right = pen_bp + x1 * size_bp / 1000.0;
                let top = base_bp - y1 * size_bp / 1000.0;
                let bottom = base_bp - y0 * size_bp / 1000.0;
                for (lx, ly) in [
                    (left, top),
                    (left, bottom),
                    (right, top),
                    (right, bottom),
                ] {
                    include_transformed_point(bounds, lx, ly, matrix, page_height);
                }
            }
            at = at.saturating_add(glyph.advance);
            self.report.glyphs += 1;
        }
        let mut block = String::new();
        block.push_str("BT\n");
        block.push_str(&format!(
            "/{} {} Tf\n",
            text_font.resource,
            format_decimal(size_bp, 4)
        ));
        let mut at = x;
        let mut current_baseline: Option<i32> = None;
        let mut current_pen_bp = 0.0f64;
        let mut items: Vec<String> = Vec::new();
        for glyph in glyphs {
            let pen_x = at.saturating_add(glyph.x_offset);
            let baseline = y.saturating_sub(glyph.y_offset);
            let target_x_bp = sp_to_bp(pen_x);
            if current_baseline != Some(baseline) {
                flush_tj(&mut block, &mut items);
                block.push_str(&format!(
                    "1 0 0 1 {} {} Tm\n",
                    format_number(target_x_bp),
                    format_number(page_height - sp_to_bp(baseline))
                ));
                current_baseline = Some(baseline);
                current_pen_bp = target_x_bp;
            } else {
                let adjustment = -(target_x_bp - current_pen_bp) * 1000.0 / size_bp;
                let written = format_number(adjustment);
                if written != "0" {
                    items.push(written);
                }
                current_pen_bp = target_x_bp;
            }
            if let Some(code) = text_font.code_string(glyph.code) {
                items.push(code);
            }
            current_pen_bp += text_font.width(glyph.code) / 1000.0 * size_bp;
            at = at.saturating_add(glyph.advance);
        }
        flush_tj(&mut block, &mut items);
        block.push_str("ET\n");
        content.emit(&block);
    }

    fn draw_image(&mut self, content: &mut Content, op: &Op) -> Result<(), Error> {
        let Op::Image {
            origin,
            u,
            v,
            data,
            mime,
            interpolate,
            ..
        } = op
        else {
            return Ok(());
        };
        let image_id = if image::is_pdf(mime, data) {
            crate::pdf_image::embed_page(self.doc, data)?
        } else {
            let image = image::decode(mime, data)?;
            self.add_image_object(image, *interpolate)?
        };
        let name = content.add_xobject(image_id);
        let (ox, oy) = (sp_to_bp(origin.x), sp_to_bp(origin.y));
        let (ux, uy) = (sp_to_bp(u.x), sp_to_bp(u.y));
        let (vx, vy) = (sp_to_bp(v.x), sp_to_bp(v.y));
        let matrix = flip_in_front([ux, uy, -vx, -vy, ox + vx, oy + vy], self.page_height);
        content.emit("q\n");
        content.emit(&format!("{} cm\n", matrix_string(matrix)));
        content.emit(&format!("/{name} Do\nQ\n"));
        let mut bounds = BBox::new(ox, oy, ox, oy);
        for (px, py) in [
            (ox + ux, oy + uy),
            (ox + vx, oy + vy),
            (ox + ux + vx, oy + uy + vy),
        ] {
            bounds.include_point(px, py);
        }
        content.include_bbox(bounds.flipped(self.page_height));
        self.report.images += 1;
        Ok(())
    }

    fn add_image_object(
        &mut self,
        image: ImageData,
        interpolate: bool,
    ) -> Result<ObjectId, Error> {
        match image {
            ImageData::Jpeg {
                width,
                height,
                color,
                inverted_cmyk,
                data,
            } => {
                let mut dict = Dictionary::new();
                dict.set("Type", object::name("XObject"));
                dict.set("Subtype", object::name("Image"));
                dict.set("Width", object::number(f64::from(width)));
                dict.set("Height", object::number(f64::from(height)));
                dict.set("ColorSpace", object::name(color.name()));
                dict.set("BitsPerComponent", object::number(8.0));
                dict.set("Filter", object::name("DCTDecode"));
                if inverted_cmyk {
                    dict.set(
                        "Decode",
                        object::array(vec![
                            object::number(1.0),
                            object::number(0.0),
                            object::number(1.0),
                            object::number(0.0),
                            object::number(1.0),
                            object::number(0.0),
                            object::number(1.0),
                            object::number(0.0),
                        ]),
                    );
                }
                if interpolate {
                    dict.set("Interpolate", Object::Boolean(true));
                }
                object::add_stream(self.doc, dict, data)
            }
            ImageData::Raw {
                width,
                height,
                color,
                pixels,
                alpha,
            } => {
                let alpha_id = match alpha {
                    Some(alpha) => {
                        let mut dict = Dictionary::new();
                        dict.set("Type", object::name("XObject"));
                        dict.set("Subtype", object::name("Image"));
                        dict.set("Width", object::number(f64::from(width)));
                        dict.set("Height", object::number(f64::from(height)));
                        dict.set("ColorSpace", object::name("DeviceGray"));
                        dict.set("BitsPerComponent", object::number(8.0));
                        if interpolate {
                            dict.set("Interpolate", Object::Boolean(true));
                        }
                        Some(object::add_stream(self.doc, dict, alpha)?)
                    }
                    None => None,
                };
                let mut dict = Dictionary::new();
                dict.set("Type", object::name("XObject"));
                dict.set("Subtype", object::name("Image"));
                dict.set("Width", object::number(f64::from(width)));
                dict.set("Height", object::number(f64::from(height)));
                dict.set("ColorSpace", object::name(color.name()));
                dict.set("BitsPerComponent", object::number(8.0));
                if let Some(id) = alpha_id {
                    dict.set("SMask", object::reference(id));
                }
                if interpolate {
                    dict.set("Interpolate", Object::Boolean(true));
                }
                object::add_stream(self.doc, dict, pixels)
            }
        }
    }

    fn draw_group(
        &mut self,
        scene: &Scene,
        body: &[Op],
        opacity: f64,
        matrix: [f64; 6],
        content: &mut Content,
        context: &mut PageContext,
    ) -> Result<(), Error> {
        let mut child = Content::new();
        self.render_ops(scene, body, &mut child, context)?;
        child.close_clips();
        let bbox = child
            .bbox
            .bbox
            .unwrap_or(BBox::new(0.0, 0.0, 1.0, 1.0))
            .expand(1.0);
        let transparent = (opacity - 1.0).abs() > 1e-9;
        let mut dict = Dictionary::new();
        dict.set("Type", object::name("XObject"));
        dict.set("Subtype", object::name("Form"));
        dict.set("FormType", object::number(1.0));
        dict.set("BBox", bbox.value());
        dict.set("Resources", child.resources_value());
        if transparent {
            let mut group = Dictionary::new();
            group.set("S", object::name("Transparency"));
            group.set("CS", object::name("DeviceRGB"));
            group.set("I", Object::Boolean(true));
            group.set("K", Object::Boolean(false));
            dict.set("Group", object::dictionary(group));
        }
        let form_id = object::add_stream(self.doc, dict, child.data.into_bytes())?;
        let name = content.add_xobject(form_id);
        let matrix = flip_matrix(matrix, self.page_height);
        content.include_bbox(bbox.transformed(matrix));
        content.emit("q\n");
        if transparent {
            if let Some(gs) =
                content.add_extgstate(ExtGStateSpec::new(Some(opacity), None, None))
            {
                content.emit(&format!("/{gs} gs\n"));
            }
        }
        content.emit(&format!("{} cm\n", matrix_string(matrix)));
        content.emit(&format!("/{name} Do\nQ\n"));
        self.report.groups += 1;
        Ok(())
    }

    fn define_mask(
        &mut self,
        scene: &Scene,
        id: u64,
        shapes: &[MaskShape],
        boxed: &[Op],
        matrix: [f64; 6],
        context: &mut PageContext,
    ) -> Result<(), Error> {
        let mut form = Content::new();
        for shape in shapes {
            self.draw_mask_shape(&mut form, shape, self.page_height)?;
        }
        self.render_ops(scene, boxed, &mut form, context)?;
        form.close_clips();
        let bbox = form
            .bbox
            .bbox
            .unwrap_or(BBox::new(0.0, 0.0, 1.0, 1.0))
            .expand(1.0);
        let mut dict = Dictionary::new();
        dict.set("Type", object::name("XObject"));
        dict.set("Subtype", object::name("Form"));
        dict.set("FormType", object::number(1.0));
        dict.set("BBox", bbox.value());
        dict.set(
            "Matrix",
            object::array(
                flip_matrix(matrix, self.page_height)
                    .into_iter()
                    .map(object::number)
                    .collect(),
            ),
        );
        dict.set("Resources", form.resources_value());
        let mut group = Dictionary::new();
        group.set("S", object::name("Transparency"));
        group.set("CS", object::name("DeviceRGB"));
        group.set("I", Object::Boolean(true));
        group.set("K", Object::Boolean(false));
        dict.set("Group", object::dictionary(group));
        let form_id = object::add_stream(self.doc, dict, form.data.into_bytes())?;
        context.masks.insert(id, form_id);
        self.report.masks += 1;
        Ok(())
    }

    fn draw_mask_shape(
        &mut self,
        content: &mut Content,
        shape: &MaskShape,
        page_height: f64,
    ) -> Result<(), Error> {
        let path = path_string(&shape.start, &shape.segments, page_height);
        let bounds = path_bounds_bp(&shape.start, &shape.segments, page_height);
        match shape.paint {
            Paint::Fill | Paint::Eofill => {
                if let Some(shading) = &shape.shading {
                    let shading: &Shading = shading;
                    let shading_name = content.add_shading(shading_dict(shading, page_height)?);
                    content.emit("q\n");
                    content.emit(&path);
                    content.emit(if shape.paint == Paint::Eofill {
                        "W* n\n"
                    } else {
                        "W n\n"
                    });
                    if let Shading::Radial {
                        affine: Some(matrix),
                        ..
                    } = shading
                    {
                        content.emit(&format!(
                            "{} cm\n",
                            matrix_string(flip_matrix(**matrix, page_height))
                        ));
                    }
                    content.emit(&format!("/{shading_name} sh\nQ\n"));
                    content.include_bbox(bounds);
                    self.report.shadings += 1;
                } else {
                    content.emit("q\n");
                    content.emit(&colour_op(shape.colour, false));
                    content.emit(&path);
                    content.emit(if shape.paint == Paint::Eofill {
                        "f*"
                    } else {
                        "f"
                    });
                    content.emit("\nQ\n");
                    content.include_bbox(bounds);
                }
            }
            Paint::Stroke => {
                content.emit("q\n");
                content.emit(&colour_op(shape.colour, true));
                content.emit(&format!(
                    "{} w\n0 J\n{} j\n{} M\n",
                    format_number(sp_to_bp(shape.width).max(0.0)),
                    shape.join.min(2),
                    format_number(shape.miter)
                ));
                content.emit(&path);
                content.emit("S\nQ\n");
                let pad = if shape.width > 0 {
                    sp_to_bp(shape.width) * shape.miter.max(1.0) / 2.0
                } else {
                    0.0
                };
                content.include_bbox(bounds.expand(pad));
            }
        }
        Ok(())
    }

    fn draw_tile_shape(
        &mut self,
        content: &mut Content,
        shape: &TileShape,
        page_height: f64,
    ) -> Result<(), Error> {
        let path = path_string(&shape.start, &shape.segments, page_height);
        let bounds = path_bounds_bp(&shape.start, &shape.segments, page_height);
        let alpha = if (shape.opacity - 1.0).abs() > 1e-9 {
            Some(shape.opacity)
        } else {
            None
        };
        let gs = content.add_extgstate(ExtGStateSpec::new(alpha, None, None));
        match shape.paint {
            Paint::Fill | Paint::Eofill => {
                content.emit("q\n");
                if let Some(gs) = &gs {
                    content.emit(&format!("/{gs} gs\n"));
                }
                content.emit(&colour_op(shape.colour, false));
                content.emit(&path);
                content.emit(if shape.paint == Paint::Eofill {
                    "f*"
                } else {
                    "f"
                });
                content.emit("\nQ\n");
                content.include_bbox(bounds);
            }
            Paint::Stroke => {
                content.emit("q\n");
                if let Some(gs) = &gs {
                    content.emit(&format!("/{gs} gs\n"));
                }
                content.emit(&colour_op(shape.colour, true));
                content.emit(&format!(
                    "{} w\n0 J\n{} j\n{} M\n[] 0 d\n",
                    format_number(sp_to_bp(shape.width).max(0.0)),
                    shape.join.min(2),
                    format_number(shape.miter)
                ));
                content.emit(&path);
                content.emit("S\nQ\n");
                let pad = if shape.width > 0 {
                    sp_to_bp(shape.width) * shape.miter.max(1.0) / 2.0
                } else {
                    0.0
                };
                content.include_bbox(bounds.expand(pad));
            }
        }
        Ok(())
    }

    fn tiling_pattern(&mut self, tiling: &Tiling, page_height: f64) -> Result<ObjectId, Error> {
        let xstep = sp_to_bp(tiling.xstep);
        let ystep = sp_to_bp(tiling.ystep);
        if xstep == 0.0 || ystep == 0.0 {
            return Err(Error::InvalidTiling);
        }
        let mut content = Content::new();
        for shape in &tiling.tile {
            self.draw_tile_shape(&mut content, shape, page_height)?;
        }
        content.close_clips();
        let [first, second] = tiling.bbox;
        let bbox = BBox::new(
            sp_to_bp(first.x),
            page_height - sp_to_bp(first.y),
            sp_to_bp(second.x),
            page_height - sp_to_bp(second.y),
        );
        let mut dict = Dictionary::new();
        dict.set("Type", object::name("Pattern"));
        dict.set("PatternType", object::number(1.0));
        dict.set("PaintType", object::number(1.0));
        dict.set("TilingType", object::number(1.0));
        dict.set("BBox", bbox.value());
        dict.set("XStep", object::number(xstep));
        dict.set("YStep", object::number(ystep));
        let matrix = flip_matrix(tiling.matrix, page_height);
        dict.set(
            "Matrix",
            object::array(matrix.into_iter().map(object::number).collect()),
        );
        dict.set("Resources", content.resources_value());
        let id = object::add_stream(self.doc, dict, content.data.into_bytes())?;
        self.report.tilings += 1;
        Ok(id)
    }
}

fn flush_tj(block: &mut String, items: &mut Vec<String>) {
    if items.is_empty() {
        return;
    }
    block.push('[');
    for (index, item) in items.iter().enumerate() {
        if index > 0 {
            block.push(' ');
        }
        block.push_str(item);
    }
    block.push_str("] TJ\n");
    items.clear();
}

fn include_transformed_point(
    bounds: &mut Bounds,
    lx: f64,
    ly: f64,
    matrix: Option<[f64; 6]>,
    page_height: f64,
) {
    let (tx, ty) = match matrix {
        Some(m) => (
            m[0] * lx + m[2] * ly + m[4],
            m[1] * lx + m[3] * ly + m[5],
        ),
        None => (lx, ly),
    };
    bounds.include_point(tx, page_height - ty);
}

fn group_body(ops: &[Op], at: usize) -> (usize, &[Op]) {
    let mut depth = 1usize;
    let mut index = at + 1;
    while index < ops.len() {
        match &ops[index] {
            Op::Group { .. } => depth += 1,
            Op::EndGroup { .. } => {
                depth -= 1;
                if depth == 0 {
                    return (index, &ops[at + 1..index]);
                }
            }
            _ => {}
        }
        index += 1;
    }
    (ops.len(), &ops[at + 1..])
}

fn function_type2(start: Colour, end: Colour) -> Object {
    let mut dict = Dictionary::new();
    dict.set("FunctionType", object::number(2.0));
    dict.set(
        "Domain",
        object::array(vec![object::number(0.0), object::number(1.0)]),
    );
    dict.set("C0", colour_array(start));
    dict.set("C1", colour_array(end));
    dict.set("N", object::number(1.0));
    object::dictionary(dict)
}

fn shading_function(stops: &[(f64, Colour)]) -> Result<Object, Error> {
    if stops.is_empty() {
        return Err(Error::InvalidShading);
    }
    let mut sorted: Vec<(f64, Colour)> = stops
        .iter()
        .map(|(position, colour)| (position.clamp(0.0, 1.0), *colour))
        .collect();
    sorted.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut unique: Vec<(f64, Colour)> = Vec::new();
    for (position, colour) in sorted {
        if let Some(last) = unique.last_mut() {
            if (last.0 - position).abs() < 1e-9 {
                last.1 = colour;
                continue;
            }
        }
        unique.push((position, colour));
    }
    if unique[0].0 > 0.0 {
        let colour = unique[0].1;
        unique.insert(0, (0.0, colour));
    }
    if unique[unique.len() - 1].0 < 1.0 {
        let colour = unique[unique.len() - 1].1;
        unique.push((1.0, colour));
    }
    if unique.len() == 1 {
        let colour = unique[0].1;
        unique.push((1.0, colour));
    }
    let mut functions = Vec::new();
    for pair in unique.windows(2) {
        functions.push(function_type2(pair[0].1, pair[1].1));
    }
    if functions.len() == 1 {
        Ok(functions.remove(0))
    } else {
        let bounds: Vec<Object> = unique[1..unique.len() - 1]
            .iter()
            .map(|(position, _)| object::number(*position))
            .collect();
        let encode: Vec<Object> = (0..functions.len())
            .flat_map(|_| [object::number(0.0), object::number(1.0)])
            .collect();
        let mut dict = Dictionary::new();
        dict.set("FunctionType", object::number(3.0));
        dict.set(
            "Domain",
            object::array(vec![object::number(0.0), object::number(1.0)]),
        );
        dict.set("Functions", object::array(functions));
        dict.set("Bounds", object::array(bounds));
        dict.set("Encode", object::array(encode));
        Ok(object::dictionary(dict))
    }
}

fn shading_dict(shading: &Shading, page_height: f64) -> Result<Dictionary, Error> {
    let mut dict = Dictionary::new();
    match shading {
        Shading::Linear { from, to, stops } => {
            dict.set("ShadingType", object::number(2.0));
            dict.set("ColorSpace", object::name("DeviceRGB"));
            dict.set(
                "Coords",
                object::array(vec![
                    object::number(sp_to_bp(from.x)),
                    object::number(page_height - sp_to_bp(from.y)),
                    object::number(sp_to_bp(to.x)),
                    object::number(page_height - sp_to_bp(to.y)),
                ]),
            );
            dict.set("Function", shading_function(stops)?);
            dict.set(
                "Extend",
                object::array(vec![Object::Boolean(true), Object::Boolean(true)]),
            );
        }
        Shading::Radial {
            from,
            from_radius,
            to,
            to_radius,
            affine: _,
            stops,
        } => {
            dict.set("ShadingType", object::number(3.0));
            dict.set("ColorSpace", object::name("DeviceRGB"));
            dict.set(
                "Coords",
                object::array(vec![
                    object::number(sp_to_bp(from.x)),
                    object::number(page_height - sp_to_bp(from.y)),
                    object::number(sp_to_bp(*from_radius)),
                    object::number(sp_to_bp(to.x)),
                    object::number(page_height - sp_to_bp(to.y)),
                    object::number(sp_to_bp(*to_radius)),
                ]),
            );
            dict.set("Function", shading_function(stops)?);
            dict.set(
                "Extend",
                object::array(vec![Object::Boolean(true), Object::Boolean(false)]),
            );
        }
    }
    Ok(dict)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scaled_points_convert_to_big_points() {
        assert_eq!(sp_to_bp(0), 0.0);
        assert_eq!(sp_to_bp(65_536), 0.996264);
        assert_eq!(sp_to_bp(72 * 65_536), 71.731009);
        assert_eq!(sp_to_bp(-65_536), -0.996264);
        assert!((SP_PER_BP - 65_781.76).abs() < 1e-6);
    }

    #[test]
    fn shading_function_stitches_stops() {
        let stops = [
            (0.0, Colour::Rgb(255, 0, 0)),
            (0.5, Colour::Rgb(0, 255, 0)),
            (1.0, Colour::Rgb(0, 0, 255)),
        ];
        let value = shading_function(&stops).expect("a function");
        match value {
            Object::Dictionary(dict) => {
                assert_eq!(
                    dict.get(b"FunctionType").ok(),
                    Some(&object::number(3.0))
                );
                assert_eq!(
                    dict.get(b"Bounds").ok(),
                    Some(&object::array(vec![object::number(0.5)]))
                );
            }
            other => panic!("expected a dictionary, got {other:?}"),
        }
    }
}
