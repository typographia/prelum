use torcular_syntax::lopdf::xref::XrefType;
pub(crate) use torcular_syntax::{Dictionary, Document, Object, ObjectId, SaveOptions, Stream};
use torcular_syntax::lopdf::PdfName;
use torcular_syntax::lopdf::StringFormat;

use crate::Error;

pub(crate) trait DictExt {
    fn with(self, key: &str, value: Object) -> Dictionary;
}

impl DictExt for Dictionary {
    fn with(mut self, key: &str, value: Object) -> Dictionary {
        self.set(key, value);
        self
    }
}

pub(crate) fn number(value: f64) -> Object {
    if !value.is_finite() {
        Object::Integer(0)
    } else if value.fract() == 0.0 && value >= i64::MIN as f64 && value <= i64::MAX as f64 {
        Object::Integer(value as i64)
    } else {
        Object::Real(value as f32)
    }
}

pub(crate) fn name(value: &str) -> Object {
    name_bytes(value.as_bytes())
}

pub(crate) fn name_bytes(value: &[u8]) -> Object {
    Object::Name(PdfName::new(value))
}

pub(crate) fn string(value: &str) -> Object {
    Object::string_literal(value.as_bytes().to_vec())
}

/// Encode a URI action target as a 7-bit ASCII PDF string.
///
/// Bytes outside printable ASCII are UTF-8 percent-encoded; existing ASCII
/// characters (including any `%XX` escapes) are kept as written.
pub(crate) fn uri_string(value: &str) -> Object {
    let mut out = Vec::with_capacity(value.len());
    for &byte in value.as_bytes() {
        if (0x21..=0x7E).contains(&byte) {
            out.push(byte);
        } else {
            const HEX: &[u8; 16] = b"0123456789ABCDEF";
            out.push(b'%');
            out.push(HEX[usize::from(byte >> 4)]);
            out.push(HEX[usize::from(byte & 0x0F)]);
        }
    }
    Object::string_literal(out)
}

/// Encode a PDF text string (metadata, outline titles).
///
/// PDF text strings are PDFDocEncoding unless prefixed by a UTF-16BE BOM.
/// UTF-8 bytes in a literal would render as mojibake in viewers, so strings
/// outside printable ASCII are written as a hexadecimal UTF-16BE string.
pub(crate) fn text_string(value: &str) -> Object {
    if value.bytes().all(|byte| (0x20..=0x7E).contains(&byte)) {
        return string(value);
    }
    let mut bytes = Vec::with_capacity(2 + value.len() * 2);
    bytes.extend_from_slice(&[0xFE, 0xFF]);
    for unit in value.encode_utf16() {
        bytes.extend_from_slice(&unit.to_be_bytes());
    }
    Object::String(torcular_syntax::PdfString::new(bytes), StringFormat::Hexadecimal)
}

pub(crate) fn array(values: Vec<Object>) -> Object {
    Object::Array(values)
}

pub(crate) fn reference(id: ObjectId) -> Object {
    Object::Reference(id)
}

pub(crate) fn dictionary(dict: Dictionary) -> Object {
    Object::Dictionary(dict)
}

pub(crate) fn new_document_with_version(version: crate::PdfVersion) -> Document {
    let mut doc = Document::with_version(format!("{}.{}", version.major, version.minor));
    doc.reference_table.cross_reference_type = XrefType::CrossReferenceTable;
    doc.binary_mark = vec![0xE2, 0xE3, 0xCF, 0xD3];
    doc
}

pub(crate) fn add_object(doc: &mut Document, object: Object) -> Result<ObjectId, Error> {
    doc.try_add_object(object).map_err(|_| Error::Format)
}

pub(crate) fn add_stream(
    doc: &mut Document,
    dict: Dictionary,
    data: Vec<u8>,
) -> Result<ObjectId, Error> {
    add_object(doc, Object::Stream(Stream::new(dict, data)))
}

pub(crate) fn save_document(doc: &mut Document) -> Result<Vec<u8>, Error> {
    let options = SaveOptions {
        use_object_streams: false,
        use_xref_streams: false,
        linearize: false,
        ..SaveOptions::default()
    };
    let mut out = Vec::new();
    doc.save_with_options(&mut out, options)
        .map_err(|_| Error::Format)?;
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn document_helper_uses_classic_xref_and_is_deterministic() {
        let mut doc = new_document_with_version(crate::PdfVersion::default());
        let catalog = add_object(
            &mut doc,
            Object::Dictionary(
                Dictionary::new()
                    .with("Type", name("Catalog"))
                    .with("Pages", reference((2, 0))),
            ),
        )
        .expect("a catalog object");
        assert_eq!(catalog, (1, 0));
        let pages = add_object(
            &mut doc,
            Object::Dictionary(
                Dictionary::new()
                    .with("Type", name("Pages"))
                    .with("Count", number(0.0))
                    .with("Kids", array(Vec::new())),
            ),
        )
        .expect("a pages object");
        assert_eq!(pages, (2, 0));
        doc.trailer.set("Root", reference(catalog));
        let first = save_document(&mut doc).expect("the document saves");
        let second = save_document(&mut doc).expect("the document saves again");
        assert_eq!(first, second);
        assert!(first.starts_with(b"%PDF-1.7\n"));
        assert!(first.windows(5).any(|window| window == b"xref\n"));
        assert!(first.ends_with(b"%%EOF"));
    }
}
