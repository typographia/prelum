//! Type 1 font embedding: the program, its encoding, and the metrics a
//! `/FontDescriptor` and `/Widths` need.
//!
//! `prelum-type1` owns the font program; this module only prepares what a PDF
//! font dictionary asks for.  The program bytes are the file as read (PFB or
//! PFA); the embedded stream drops the PFB segment headers, the way pdfTeX
//! writes `/FontFile`, and declares the clear and encrypted lengths in
//! `Length1` and `Length2`.

use std::collections::BTreeMap;

use prelum_type1::{Outline, Segment, Type1};

use crate::subset;

/// A Type 1 font program a writer can embed whole.
///
/// The bytes are the font file as read (PFB or PFA); the encoding is the
/// code-to-glyph-name table the document uses, when it differs from the
/// program's built-in one.
pub struct Type1Program<'a> {
    /// The font program file as read.
    pub data: &'a [u8],
    /// The document's encoding, or `None` for the program's built-in one.
    pub encoding: Option<&'a [Option<Box<[u8]>>]>,
}

/// A Type 1 program prepared for a `/FontFile` stream.
pub(crate) struct ProgramStream {
    pub(crate) data: Vec<u8>,
    pub(crate) length1: usize,
    pub(crate) length2: usize,
    pub(crate) length3: usize,
}

/// The metrics and encoding one embedded Type 1 face needs.
pub(crate) struct Face {
    pub(crate) program: ProgramStream,
    pub(crate) base_name: String,
    pub(crate) bbox: [f64; 4],
    pub(crate) italic_angle: f64,
    pub(crate) ascent: f64,
    pub(crate) descent: f64,
    pub(crate) cap_height: f64,
    pub(crate) first_char: u8,
    pub(crate) last_char: u8,
    /// Widths in 1/1000 of the text size, indexed by code.
    pub(crate) widths: [f64; 256],
    /// Whether a code names a glyph the program actually carries.
    pub(crate) valid: [bool; 256],
    /// Glyph ink bounds in 1/1000 em units: `[x0, y0, x1, y1]`, y up.
    pub(crate) ink: [Option<[f64; 4]>; 256],
    /// The effective code-to-glyph-name table.
    pub(crate) encoding: Vec<Option<Box<[u8]>>>,
    pub(crate) units_per_em: i32,
}

impl Face {
    /// Read the program and prepare everything the font dictionary needs.
    ///
    /// `tfm_widths` holds the widths the layout used, in 1/1000 em, indexed
    /// by code; they take precedence over the program's own widths so the
    /// PDF agrees with the TFM the page was set from.  `metric_width` answers
    /// the font's TFM width for any code, including ones the page did not
    /// draw, so `/Widths` can cover the whole `FirstChar..LastChar` range
    /// with TFM metrics rather than the Type 1 program's own widths.
    pub(crate) fn new(
        program: Type1Program<'_>,
        tfm_widths: &BTreeMap<u32, f64>,
        metric_width: &dyn Fn(u32) -> Option<f64>,
        fallback_name: &[u8],
    ) -> Option<Face> {
        let (clear, binary) = split_program(program.data)?;
        let mut type1 = Type1::parse(program.data).ok()?;
        if let Some(encoding) = program.encoding {
            if encoding.len() == 256 {
                type1.set_encoding(encoding);
            }
        }
        let units_per_em = type1.units_per_em();
        if units_per_em <= 0 {
            return None;
        }
        let scale = 1000.0 / f64::from(units_per_em);
        let meta = ClearMeta::parse(&clear);
        let bbox = meta
            .bbox
            .map(|bounds| {
                [
                    bounds[0] * scale,
                    bounds[1] * scale,
                    bounds[2] * scale,
                    bounds[3] * scale,
                ]
            })
            .unwrap_or([-200.0, -200.0, 1000.0, 900.0]);
        let italic_angle = meta.italic_angle.unwrap_or(0.0);
        let full_name = sanitize_name(meta.font_name.as_deref().unwrap_or(&[]), fallback_name);
        let encoding = type1.encoding().to_vec();
        let mut widths = [0.0f64; 256];
        let mut valid = [false; 256];
        let mut ink: [Option<[f64; 4]>; 256] = [None; 256];
        let mut cap_height = 0.0f64;
        for code in 0..256usize {
            let Some(name) = encoding[code].as_deref() else {
                continue;
            };
            if name == b".notdef" {
                continue;
            }
            match type1.outline_units(u32::try_from(code).ok()?) {
                Ok(Some(outline)) => {
                    valid[code] = true;
                    widths[code] = round_width(f64::from(outline.width) * scale);
                    if let Some(bounds) = outline_bounds(&outline) {
                        let scaled = [
                            bounds[0] * scale,
                            bounds[1] * scale,
                            bounds[2] * scale,
                            bounds[3] * scale,
                        ];
                        ink[code] = Some(scaled);
                        if name == b"H" && cap_height == 0.0 && scaled[3] > 0.0 {
                            cap_height = scaled[3];
                        }
                    }
                }
                Ok(None) => {}
                Err(_) => {
                    valid[code] = true;
                    ink[code] = Some(bbox);
                }
            }
        }
        for code in 0..256u32 {
            if let Some(width) = metric_width(code) {
                if let Some(slot) = widths.get_mut(code as usize) {
                    *slot = round_width(width);
                }
            }
        }
        for (&code, &width) in tfm_widths {
            let Ok(code) = usize::try_from(code) else {
                continue;
            };
            if let Some(slot) = widths.get_mut(code) {
                if valid[code] {
                    *slot = round_width(width);
                }
            }
        }
        for width in &mut widths {
            *width = round_pdf_width(*width);
        }
        let mut used_names = BTreeMap::new();
        for &code in tfm_widths.keys() {
            let Ok(index) = usize::try_from(code) else {
                continue;
            };
            if valid.get(index).copied().unwrap_or(false) {
                if let Some(name) = encoding[index].as_deref() {
                    used_names.insert(code, name.to_vec());
                }
            }
        }
        let mut program = make_stream(clear.clone(), binary.clone());
        let mut base_name = full_name.clone();
        if !used_names.is_empty() {
            let tag = subset_tag(&full_name, &used_names);
            let subset_name = format!("{tag}+{full_name}");
            if let Some(subset) =
                subset::subset(&clear, &binary, &subset_name, &used_names)
            {
                program = make_stream(subset.clear, subset.binary);
                base_name = subset_name;
                let mut subset_valid = [false; 256];
                for code in used_names.keys() {
                    if let Ok(index) = usize::try_from(*code) {
                        if let Some(slot) = subset_valid.get_mut(index) {
                            *slot = true;
                        }
                    }
                }
                valid = subset_valid;
            }
        }
        let first_char = u8::try_from(valid.iter().position(|&seen| seen)?).ok()?;
        let last_char = u8::try_from(valid.iter().rposition(|&seen| seen)?).ok()?;
        let ascent = bbox[3];
        let descent = bbox[1];
        if cap_height <= 0.0 {
            cap_height = (ascent * 0.7).max(0.0);
        }
        Some(Face {
            program,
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
        })
    }
}

/// Round a width in 1/1000 em to thousandths, which is well below one
/// scaled point and keeps the serialized numbers short.
pub(crate) fn round_width(value: f64) -> f64 {
    if !value.is_finite() {
        return 0.0;
    }
    let rounded = (value * 1000.0).round() / 1000.0;
    if rounded == 0.0 {
        0.0
    } else {
        rounded
    }
}

/// Round a `/Widths` entry the way pdfTeX prints it: one decimal place in
/// thousandths of an em.
pub(crate) fn round_pdf_width(value: f64) -> f64 {
    if !value.is_finite() {
        return 0.0;
    }
    let rounded = (value * 10.0).round() / 10.0;
    if rounded == 0.0 {
        0.0
    } else {
        rounded
    }
}

/// Split a PFB or PFA program into its clear header and raw eexec section.
fn split_program(data: &[u8]) -> Option<(Vec<u8>, Vec<u8>)> {
    if data.first() == Some(&0x80) {
        split_pfb(data)
    } else {
        split_pfa(data)
    }
}

fn split_pfb(data: &[u8]) -> Option<(Vec<u8>, Vec<u8>)> {
    let mut at = 0usize;
    let mut clear = Vec::new();
    let mut binary = Vec::new();
    let mut seen_binary = false;
    while at + 6 <= data.len() {
        if data[at] != 0x80 {
            return None;
        }
        let kind = data[at + 1];
        let length = u32::from_le_bytes([data[at + 2], data[at + 3], data[at + 4], data[at + 5]]);
        let length = usize::try_from(length).ok()?;
        let body = data.get(at + 6..at + 6 + length)?;
        at += 6 + length;
        match kind {
            1 => {
                if !seen_binary {
                    clear.extend_from_slice(body);
                }
            }
            2 => {
                seen_binary = true;
                binary.extend_from_slice(body);
            }
            3 => break,
            _ => return None,
        }
    }
    if clear.is_empty() || binary.is_empty() {
        return None;
    }
    Some((clear, binary))
}

fn split_pfa(data: &[u8]) -> Option<(Vec<u8>, Vec<u8>)> {
    let eexec = find(data, b"eexec")?;
    let mut split = eexec + b"eexec".len();
    while split < data.len() && data[split].is_ascii_whitespace() {
        split += 1;
    }
    let clear = data.get(..split)?.to_vec();
    let rest = data.get(split..)?;
    let end = find(rest, b"cleartomark").unwrap_or(rest.len());
    let mut binary = Vec::new();
    let mut high: Option<u8> = None;
    for &byte in rest.get(..end)? {
        if byte.is_ascii_whitespace() {
            continue;
        }
        let Some(digit) = hex_digit(byte) else {
            break;
        };
        match high.take() {
            None => high = Some(digit),
            Some(high) => binary.push((high << 4) | digit),
        }
    }
    while binary.last() == Some(&0) {
        binary.pop();
    }
    if binary.is_empty() {
        return None;
    }
    Some((clear, binary))
}

fn make_stream(clear: Vec<u8>, binary: Vec<u8>) -> ProgramStream {
    let mut payload = Vec::with_capacity(clear.len() + binary.len());
    let length1 = clear.len();
    let length2 = binary.len();
    payload.extend_from_slice(&clear);
    payload.extend_from_slice(&binary);
    ProgramStream {
        data: payload,
        length1,
        length2,
        length3: 0,
    }
}

/// A deterministic six-letter subset prefix from the base name and the kept
/// glyph named codes.
fn subset_tag(base_name: &str, used: &BTreeMap<u32, Vec<u8>>) -> String {
    let mut parts: Vec<Vec<u8>> = Vec::with_capacity(used.len() * 3 + 2);
    parts.push(base_name.as_bytes().to_vec());
    parts.push(b"+".to_vec());
    for (code, name) in used {
        parts.push(code.to_be_bytes().to_vec());
        parts.push(name.clone());
        parts.push(b"/".to_vec());
    }
    let refs: Vec<&[u8]> = parts.iter().map(Vec::as_slice).collect();
    subset::tag(&refs)
}

/// The Unicode text a glyph name stands for, in the form a `/ToUnicode` map
/// writes: TeX's `ff`/`fi`/`fl`/`ffi`/`ffl` are spelled as their letters,
/// `uniXXXX`/`uXXXXX` are decoded as the AGL does, and the rest goes through
/// `prelum-type1`'s table.
pub(crate) fn glyph_unicode_text(name: &[u8]) -> Option<String> {
    match name {
        b"ff" => return Some("ff".to_string()),
        b"fi" => return Some("fi".to_string()),
        b"fl" => return Some("fl".to_string()),
        b"ffi" => return Some("ffi".to_string()),
        b"ffl" => return Some("ffl".to_string()),
        _ => {}
    }
    if let Some(rest) = name.strip_prefix(b"uni") {
        if rest.len() == 4 {
            if let Some(character) = hex_code(rest) {
                return Some(character.to_string());
            }
        }
    }
    if let Some(rest) = name.strip_prefix(b"u") {
        if (4..=6).contains(&rest.len()) {
            if let Some(character) = hex_code(rest) {
                return Some(character.to_string());
            }
        }
    }
    prelum_type1::unicode(name).map(|character| character.to_string())
}

fn hex_code(bytes: &[u8]) -> Option<char> {
    let text = std::str::from_utf8(bytes).ok()?;
    let code = u32::from_str_radix(text, 16).ok()?;
    char::from_u32(code)
}

fn hex_digit(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

struct ClearMeta {
    font_name: Option<Vec<u8>>,
    bbox: Option<[f64; 4]>,
    italic_angle: Option<f64>,
}

impl ClearMeta {
    fn parse(clear: &[u8]) -> ClearMeta {
        ClearMeta {
            font_name: parse_name_after(clear, b"/FontName"),
            bbox: parse_numbers_after(clear, b"/FontBBox", 4).map(|values| {
                let [a, b, c, d] = [values[0], values[1], values[2], values[3]];
                [a.min(c), b.min(d), a.max(c), b.max(d)]
            }),
            italic_angle: parse_numbers_after(clear, b"/ItalicAngle", 1).map(|values| values[0]),
        }
    }
}

fn parse_name_after(clear: &[u8], marker: &[u8]) -> Option<Vec<u8>> {
    let mut at = find(clear, marker)? + marker.len();
    while let Some(&byte) = clear.get(at) {
        if !byte.is_ascii_whitespace() {
            break;
        }
        at += 1;
    }
    if clear.get(at) == Some(&b'/') {
        at += 1;
    }
    let start = at;
    while let Some(&byte) = clear.get(at) {
        if byte.is_ascii_whitespace() || is_delimiter(byte) {
            break;
        }
        at += 1;
    }
    (at > start).then(|| clear[start..at].to_vec())
}

fn parse_numbers_after(clear: &[u8], marker: &[u8], count: usize) -> Option<Vec<f64>> {
    let mut at = find(clear, marker)? + marker.len();
    let mut values = Vec::with_capacity(count);
    while at < clear.len() && values.len() < count {
        let byte = clear[at];
        if byte.is_ascii_whitespace()
            || matches!(
                byte,
                b'{' | b'}' | b'[' | b']' | b'(' | b')' | b'<' | b'>' | b','
            )
        {
            at += 1;
            continue;
        }
        if matches!(byte, b'/' | b'%') {
            break;
        }
        let start = at;
        while let Some(&next) = clear.get(at) {
            if next.is_ascii_whitespace() || is_delimiter(next) {
                break;
            }
            at += 1;
        }
        let text = std::str::from_utf8(&clear[start..at]).ok()?;
        values.push(text.parse::<f64>().ok()?);
    }
    (values.len() == count).then_some(values)
}

fn is_delimiter(byte: u8) -> bool {
    matches!(
        byte,
        b' ' | b'\t'
            | b'\r'
            | b'\n'
            | 0x0c
            | b'('
            | b')'
            | b'<'
            | b'>'
            | b'['
            | b']'
            | b'{'
            | b'}'
            | b'/'
            | b'%'
    )
}

fn find(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || needle.len() > haystack.len() {
        return None;
    }
    haystack
        .windows(needle.len())
        .position(|window| window == needle)
}

pub(crate) fn sanitize_name(raw: &[u8], fallback: &[u8]) -> String {
    let source = if raw.is_empty() { fallback } else { raw };
    let mut name = String::new();
    for &byte in source {
        if byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b'+') {
            name.push(char::from(byte));
        } else {
            name.push('_');
        }
    }
    if name.is_empty() || name.bytes().all(|byte| byte == b'_') {
        name = "Font".to_string();
    }
    name
}

fn outline_bounds(outline: &Outline) -> Option<[f64; 4]> {
    let mut bounds: Option<[f64; 4]> = None;
    let mut include = |x: i32, y: i32| {
        let x = f64::from(x);
        let y = f64::from(y);
        match &mut bounds {
            Some(b) => {
                b[0] = b[0].min(x);
                b[1] = b[1].min(y);
                b[2] = b[2].max(x);
                b[3] = b[3].max(y);
            }
            None => bounds = Some([x, y, x, y]),
        }
    };
    for segment in &outline.segments {
        match *segment {
            Segment::MoveTo(x, y) | Segment::LineTo(x, y) => include(x, y),
            Segment::CurveTo(ax, ay, bx, by, cx, cy) => {
                include(ax, ay);
                include(bx, by);
                include(cx, cy);
            }
            Segment::Close => {}
        }
    }
    bounds
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pfb_segment(out: &mut Vec<u8>, kind: u8, body: &[u8]) {
        out.push(0x80);
        out.push(kind);
        out.extend_from_slice(&u32::try_from(body.len()).unwrap().to_le_bytes());
        out.extend_from_slice(body);
    }

    #[test]
    fn pfb_payload_drops_headers_and_trailing_zeros() {
        let clear = b"%!PS-AdobeFont-1.0: Test\ncurrentfile eexec\n";
        let binary = [0xDEu8, 0xAD, 0xBE, 0xEF];
        let mut program = Vec::new();
        pfb_segment(&mut program, 1, clear);
        pfb_segment(&mut program, 2, &binary);
        pfb_segment(&mut program, 1, b"000000\ncleartomark\n");
        pfb_segment(&mut program, 3, b"");
        let (split_clear, split_binary) = split_program(&program).expect("a PFB splits");
        assert_eq!(split_clear, clear);
        assert_eq!(split_binary, binary);
        let stream = make_stream(split_clear, split_binary);
        assert_eq!(stream.length1, clear.len());
        assert_eq!(stream.length2, binary.len());
        assert_eq!(stream.length3, 0);
        assert_eq!(&stream.data[..clear.len()], clear);
        assert_eq!(&stream.data[clear.len()..], binary);
    }

    #[test]
    fn pfa_hex_payload_matches_the_pfb_binary() {
        let clear = b"%!PS-AdobeFont-1.0: Test\ncurrentfile eexec\n";
        let binary = [0x12u8, 0xAB, 0xCD, 0xEF];
        let mut program = clear.to_vec();
        for byte in binary {
            program.extend_from_slice(format!("{byte:02x}").as_bytes());
        }
        program.extend_from_slice(b"\n0000000000\ncleartomark\n");
        let (split_clear, split_binary) = split_program(&program).expect("a PFA splits");
        assert!(split_clear.starts_with(b"%!PS-AdobeFont-1.0: Test"));
        assert_eq!(split_binary, binary);
        let stream = make_stream(split_clear, split_binary);
        assert_eq!(stream.length1, clear.len());
        assert_eq!(stream.length2, binary.len());
        assert_eq!(stream.length3, 0);
        assert_eq!(&stream.data[..clear.len()], clear);
        assert_eq!(&stream.data[clear.len()..], binary);
    }

    #[test]
    fn clear_text_metadata_is_read() {
        let clear = concat!(
            "%!PS-AdobeFont-1.0: TestFont 1.0\n",
            "11 dict begin\n",
            "/FontInfo 7 dict dup begin\n",
            "/ItalicAngle -12.5 def\n",
            "end readonly def\n",
            "/FontName /TestFont def\n",
            "/FontBBox {-40 -250 1009 750 } readonly def\n",
            "currentfile eexec\n",
        );
        let meta = ClearMeta::parse(clear.as_bytes());
        assert_eq!(meta.font_name.as_deref(), Some(&b"TestFont"[..]));
        assert_eq!(meta.bbox, Some([-40.0, -250.0, 1009.0, 750.0]));
        assert_eq!(meta.italic_angle, Some(-12.5));
    }

    #[test]
    fn names_are_sanitized_for_the_pdf_name() {
        assert_eq!(sanitize_name(b"CMR10", b"fallback"), "CMR10");
        assert_eq!(sanitize_name(b"Some Font/1", b"fallback"), "Some_Font_1");
        assert_eq!(sanitize_name(b"", b"cmr10"), "cmr10");
        assert_eq!(sanitize_name(b"   ", b"x"), "Font");
    }
}

/// The PostScript name pdfTeX gives a fake-transformed font: the base name
/// with `-Slant_<1000×>` and/or `-Extend_<1000×>` appended
/// (pdftexdir/mapfile.c, `new_font_name`).
pub(crate) fn fake_font_name(base: &str, slant: f64, extend: f64) -> String {
    let mut name = base.to_string();
    if slant != 0.0 {
        name.push_str(&format!("-Slant_{}", (slant * 1000.0).round() as i64));
    }
    if extend != 1.0 {
        name.push_str(&format!("-Extend_{}", (extend * 1000.0).round() as i64));
    }
    name
}

#[cfg(test)]
mod fake_name_tests { use super::fake_font_name; #[test] fn a_fake_font_name_names_its_transform() { assert_eq!(fake_font_name("ABCDEF+CMR10", 0.167, 1.0), "ABCDEF+CMR10-Slant_167"); assert_eq!(fake_font_name("ABCDEF+CMR10", 0.0, 0.5), "ABCDEF+CMR10-Extend_500"); assert_eq!(fake_font_name("ABCDEF+CMR10", -0.1, 1.2), "ABCDEF+CMR10-Slant_-100-Extend_1200"); assert_eq!(fake_font_name("CMR10", 0.0, 1.0), "CMR10"); } }
