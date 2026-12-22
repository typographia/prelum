//! OpenType/CFF metadata, subsetting, and the ToUnicode CMap.
//!
//! `prelum-pdf` does not parse outlines — `prelum-font-otf` owns that in the
//! provider — but a PDF font descriptor needs the program's flavor (CFF or
//! TrueType), its PostScript name, its bounding box and its embedding
//! permission, and a Type 0 font needs a `/ToUnicode` CMap.  The sfnt
//! directory reader and the subsetter live in `sfnt`; this module reads the
//! descriptor fields from it and decides when a subset is safe.

use std::collections::{BTreeMap, BTreeSet};

use crate::font::sanitize_name;
use crate::sfnt::{bytes_of, directory, i16_at, u16_at};

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum OpenTypeFlavor {
    Cff,
    TrueType,
}

pub(crate) struct OpenTypeMeta {
    pub(crate) flavor: OpenTypeFlavor,
    pub(crate) base_name: String,
    pub(crate) bbox: [f64; 4],
    pub(crate) ascent: f64,
    pub(crate) descent: f64,
    pub(crate) cap_height: f64,
    pub(crate) allows_embedding: bool,
    /// OS/2 `fsType` bit 8: the license forbids embedding only a subset.
    pub(crate) no_subsetting: bool,
}

impl OpenTypeMeta {
    /// Read the descriptor fields and flavor from an OpenType/TrueType file.
    pub(crate) fn parse(data: &[u8], fallback_name: &[u8]) -> Option<OpenTypeMeta> {
        let tables = directory(data)?;
        let cff = bytes_of(data, &tables, b"CFF ");
        let glyf = bytes_of(data, &tables, b"glyf");
        let flavor = if cff.is_some() {
            OpenTypeFlavor::Cff
        } else if glyf.is_some() {
            OpenTypeFlavor::TrueType
        } else {
            return None;
        };
        let head = bytes_of(data, &tables, b"head");
        let units_per_em = head.and_then(|head| {
            let units = i32::from(u16_at(head, 18)?);
            (16..=16_384).contains(&units).then_some(units)
        });
        let head_bbox = head.and_then(|head| {
            if head.len() < 44 {
                return None;
            }
            Some([
                f64::from(i16_at(head, 36)?),
                f64::from(i16_at(head, 38)?),
                f64::from(i16_at(head, 40)?),
                f64::from(i16_at(head, 42)?),
            ])
        });
        let units_per_em = f64::from(units_per_em.unwrap_or(1000));
        let scale = 1000.0 / units_per_em;
        let bbox = head_bbox
            .map(|bounds| {
                [
                    bounds[0] * scale,
                    bounds[1] * scale,
                    bounds[2] * scale,
                    bounds[3] * scale,
                ]
            })
            .unwrap_or([-200.0, -200.0, 1000.0, 900.0]);
        let (ascent, descent) = bytes_of(data, &tables, b"hhea")
            .and_then(|hhea| {
                if hhea.len() < 8 {
                    return None;
                }
                Some((
                    f64::from(i16_at(hhea, 4)?) * scale,
                    f64::from(i16_at(hhea, 6)?) * scale,
                ))
            })
            .unwrap_or((bbox[3], bbox[1]));
        let os2 = bytes_of(data, &tables, b"OS/2");
        let cap_height = os2
            .filter(|table| table.len() >= 90)
            .and_then(|table| {
                let version = u16_at(table, 0)?;
                if version < 2 {
                    return None;
                }
                let cap = f64::from(i16_at(table, 88)?) * scale;
                (cap > 0.0).then_some(cap)
            })
            .unwrap_or_else(|| (bbox[3] * 0.7).max(0.0));
        let fs_type = os2
            .and_then(|table| {
                if table.len() < 10 {
                    return None;
                }
                u16_at(table, 8)
            })
            .unwrap_or(0);
        let allows_embedding = fs_type & 0x0002 == 0;
        let no_subsetting = fs_type & 0x0100 != 0;
        let base_name = bytes_of(data, &tables, b"name")
            .and_then(parse_postscript_name)
            .map(|name| sanitize_name(&name, fallback_name))
            .unwrap_or_else(|| sanitize_name(&[], fallback_name));
        Some(OpenTypeMeta {
            flavor,
            base_name,
            bbox,
            ascent,
            descent,
            cap_height,
            allows_embedding,
            no_subsetting,
        })
    }
}

/// A subset OpenType/TrueType program and the tagged name its dictionaries
/// carry.
pub(crate) struct SubsetProgram {
    pub(crate) data: Vec<u8>,
    pub(crate) base_name: String,
}

/// Subset `data` to `.notdef` and `used`, returning `None` when the license
/// forbids subsetting or the program is not in a shape the subsetter can
/// safely rebuild; the caller then embeds the whole program.
pub(crate) fn subset(
    data: &[u8],
    meta: &OpenTypeMeta,
    used: &BTreeSet<u16>,
) -> Option<SubsetProgram> {
    if meta.no_subsetting || used.is_empty() {
        return None;
    }
    let data = crate::sfnt::subset(data, meta.flavor, used)?;
    let tag = glyph_subset_tag(&meta.base_name, meta.flavor, used);
    let base_name = format!("{tag}+{}", meta.base_name);
    Some(SubsetProgram { data, base_name })
}

fn glyph_subset_tag(base_name: &str, flavor: OpenTypeFlavor, used: &BTreeSet<u16>) -> String {
    let mut parts: Vec<Vec<u8>> = Vec::with_capacity(used.len() * 2 + 3);
    parts.push(base_name.as_bytes().to_vec());
    parts.push(b"+".to_vec());
    parts.push(
        match flavor {
            OpenTypeFlavor::Cff => b"CFF ".to_vec(),
            OpenTypeFlavor::TrueType => b"glyf".to_vec(),
        },
    );
    for &gid in used {
        parts.push(gid.to_be_bytes().to_vec());
        parts.push(b"/".to_vec());
    }
    let refs: Vec<&[u8]> = parts.iter().map(Vec::as_slice).collect();
    crate::subset::tag(&refs)
}

fn parse_postscript_name(table: &[u8]) -> Option<Vec<u8>> {
    let count = usize::from(u16_at(table, 2)?);
    let strings = usize::from(u16_at(table, 4)?);
    let mut best: Option<(u8, Vec<u8>)> = None;
    for index in 0..count {
        let record = 6 + 12 * index;
        let platform = u16_at(table, record)?;
        let encoding = u16_at(table, record + 2)?;
        let language = u16_at(table, record + 4)?;
        if u16_at(table, record + 6)? != 6 {
            continue;
        }
        let length = usize::from(u16_at(table, record + 8)?);
        let offset = usize::from(u16_at(table, record + 10)?);
        let start = strings.checked_add(offset)?;
        let bytes = table.get(start..start.checked_add(length)?)?;
        let decoded = match platform {
            3 | 0 => decode_utf16be(bytes),
            1 => Some(bytes.to_vec()),
            _ => None,
        };
        let Some(decoded) = decoded else { continue };
        let priority = match (platform, encoding, language) {
            (3, 1, 0x409) => 0,
            (3, _, 0x409) => 1,
            (3, _, _) => 2,
            (0, _, _) => 3,
            (1, _, 0) => 4,
            (1, _, _) => 5,
            _ => 6,
        };
        if best.as_ref().map_or(true, |(best, _)| priority < *best) {
            best = Some((priority, decoded));
        }
    }
    best.map(|(_, name)| name)
}

fn decode_utf16be(bytes: &[u8]) -> Option<Vec<u8>> {
    if bytes.len() % 2 != 0 {
        return None;
    }
    let units: Vec<u16> = bytes
        .chunks_exact(2)
        .map(|pair| u16::from_be_bytes([pair[0], pair[1]]))
        .collect();
    String::from_utf16(&units).ok().map(String::into_bytes)
}

/// A `/ToUnicode` CMap mapping one- or two-byte character codes to UTF-16BE.
///
/// Entries are sorted by code and written in blocks of at most 100, the limit
/// the CMap specification places on a single `beginbfchar` section.
pub(crate) fn to_unicode_cmap(entries: &[(u32, String)], code_bytes: usize) -> Vec<u8> {
    let mut map: BTreeMap<u32, &str> = BTreeMap::new();
    for (code, text) in entries {
        if !text.is_empty() {
            map.entry(*code).or_insert(text.as_str());
        }
    }
    let code_width = code_bytes.max(1) * 2;
    let mut out = String::new();
    out.push_str("/CIDInit /ProcSet findresource begin\n");
    out.push_str("12 dict begin\nbegincmap\n");
    out.push_str("/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n");
    out.push_str("/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n");
    out.push_str("1 begincodespacerange\n");
    if code_width == 2 {
        out.push_str("<00> <FF>\n");
    } else {
        out.push_str("<0000> <FFFF>\n");
    }
    out.push_str("endcodespacerange\n");
    let entries: Vec<(u32, &str)> = map.into_iter().collect();
    for chunk in entries.chunks(100) {
        out.push_str(&format!("{} beginbfchar\n", chunk.len()));
        for (code, text) in chunk {
            out.push('<');
            out.push_str(&format!("{code:0code_width$X}"));
            out.push_str("> <");
            for unit in text.encode_utf16() {
                out.push_str(&format!("{unit:04X}"));
            }
            out.push_str(">\n");
        }
        out.push_str("endbfchar\n");
    }
    out.push_str("endcmap\n");
    out.push_str("CMapName currentdict /CMap defineresource pop\nend\nend\n");
    out.into_bytes()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn to_unicode_cmap_writes_blocks_and_utf16() {
        let entries: Vec<(u32, String)> = (0..150u32)
            .map(|code| (code, format!("x{code}")))
            .collect();
        let cmap = String::from_utf8(to_unicode_cmap(&entries, 2)).expect("ASCII CMap");
        assert!(cmap.contains("<0000> <FFFF>"));
        assert!(cmap.contains("100 beginbfchar"));
        assert!(cmap.contains("50 beginbfchar"));
        assert_eq!(cmap.matches("beginbfchar").count(), 2);
        let ligature = to_unicode_cmap(&[(27, "fi".to_string())], 2);
        let text = String::from_utf8(ligature).expect("ASCII CMap");
        assert!(text.contains("<001B> <00660069>"), "{text}");
    }
}
