//! Type 1 subsetting: keep the used CharStrings and rebuild the eexec section.
//!
//! The format is the one `prelum-type1` reads: a clear-text dictionary ending
//! in `currentfile eexec`, followed by the eexec-encrypted private dictionary.
//! Subsetting reuses the original clear header (updating `/FontName` and
//! `/Encoding`) and the original private dictionary prefix (private parameters,
//! `/Subrs`, `/OtherSubrs`), replaces only the `/CharStrings` entries, and
//! re-encrypts the eexec section.  The charstring blobs are copied while still
//! encrypted, so every subroutine reference and `lenIV` padding stays valid.
//!
//! The eexec and charstring ciphers are the Type 1 specification's; the token
//! framing follows the Type 1 reader in `prelum-type1` (same project), so the
//! two agree on `RD ... ND` entries.

use std::collections::{BTreeMap, BTreeSet};

const EEXEC_KEY: u16 = 55_665;
const EEXEC_PAD: usize = 4;

/// A deterministic six-letter subset prefix from the byte parts of a key.
/// Shared by the Type 1 and sfnt subsetters so a subset name depends only on
/// the base name and the kept codes/glyphs.
pub(crate) fn tag(parts: &[&[u8]]) -> String {
    let mut hash = 0x811c_9dc5u32;
    for part in parts {
        for &byte in *part {
            hash ^= u32::from(byte);
            hash = hash.wrapping_mul(0x0100_0193);
        }
    }
    let mut tag = String::with_capacity(6);
    for _ in 0..6 {
        let letter = b'A' + u8::try_from(hash % 26).unwrap_or(0);
        tag.push(char::from(letter));
        hash /= 26;
    }
    tag
}

/// A subset program's clear header and newly encrypted eexec section.
pub(crate) struct SubsetProgram {
    pub(crate) clear: Vec<u8>,
    pub(crate) binary: Vec<u8>,
}

/// Keep only the glyphs named in `used` (and `.notdef`) and the used codes in
/// the font's `/Encoding`.
///
/// Returns `None` when the program is not in a shape the subsetter can safely
/// rebuild; the caller then embeds the whole program.
pub(crate) fn subset(
    clear: &[u8],
    binary: &[u8],
    base_name: &str,
    used: &BTreeMap<u32, Vec<u8>>,
) -> Option<SubsetProgram> {
    let plain = decrypt(binary, EEXEC_KEY);
    let plain = plain.get(EEXEC_PAD..)?;
    let parsed = parse_charstrings(plain)?;
    let wanted: BTreeSet<&[u8]> = used.values().map(Vec::as_slice).collect();
    let present: BTreeSet<&[u8]> = parsed
        .entries
        .iter()
        .map(|entry| entry.name.as_slice())
        .collect();
    if wanted.iter().any(|name| !present.contains(name)) {
        return None;
    }
    let kept: Vec<&GlyphEntry> = parsed
        .entries
        .iter()
        .filter(|entry| {
            entry.name.as_slice() == b".notdef" || wanted.contains(entry.name.as_slice())
        })
        .collect();
    if !kept
        .iter()
        .any(|entry| entry.name.as_slice() == b".notdef")
    {
        return None;
    }
    if kept.is_empty() {
        return None;
    }
    let mut new_plain = Vec::new();
    new_plain.extend_from_slice(plain.get(..parsed.marker)?);
    new_plain.extend_from_slice(format!("/CharStrings {} dict dup begin\n", kept.len()).as_bytes());
    for entry in &kept {
        new_plain.push(b'/');
        new_plain.extend_from_slice(&entry.name);
        new_plain.extend_from_slice(format!(" {} RD ", entry.blob.len()).as_bytes());
        new_plain.extend_from_slice(&entry.blob);
        new_plain.extend_from_slice(b" ND\n");
    }
    new_plain.extend_from_slice(plain.get(parsed.tail..)?);
    let mut padded = vec![0u8; EEXEC_PAD];
    padded.extend_from_slice(&new_plain);
    let new_binary = encrypt(&padded, EEXEC_KEY);

    let new_clear = patch_font_name(clear, base_name)?;
    let new_clear = patch_encoding(&new_clear, used)?;
    Some(SubsetProgram {
        clear: new_clear,
        binary: new_binary,
    })
}

struct GlyphEntry {
    name: Vec<u8>,
    blob: Vec<u8>,
}

struct ParsedCharStrings {
    marker: usize,
    tail: usize,
    entries: Vec<GlyphEntry>,
}

fn parse_charstrings(plain: &[u8]) -> Option<ParsedCharStrings> {
    let marker = find(plain, b"/CharStrings")?;
    let mut cursor = Cursor::new(plain, marker + b"/CharStrings".len());
    let _count = cursor.int()?;
    let mut found_begin = false;
    while !cursor.at_end() {
        if cursor.word() == Some(b"begin") {
            found_begin = true;
            break;
        }
    }
    if !found_begin {
        return None;
    }
    let mut entries = Vec::new();
    let tail;
    loop {
        cursor.skip();
        if cursor.at_end() {
            return None;
        }
        if cursor.peek() == Some(b'/') {
            let name = cursor.name()?.to_vec();
            let len = usize::try_from(cursor.int()?).ok()?;
            let op = cursor.word()?;
            if op != b"RD" && op != b"-|" {
                return None;
            }
            let blob = cursor.bytes(len)?.to_vec();
            let end = cursor.word()?;
            if end != b"ND" && end != b"|-" && end != b"|-|" {
                return None;
            }
            entries.push(GlyphEntry { name, blob });
        } else {
            let start = cursor.at;
            let word = cursor.word()?;
            if word == b"end" {
                tail = start;
                break;
            }
            return None;
        }
    }
    if entries.is_empty() {
        return None;
    }
    Some(ParsedCharStrings {
        marker,
        tail,
        entries,
    })
}

fn patch_font_name(clear: &[u8], new_name: &str) -> Option<Vec<u8>> {
    let marker = find(clear, b"/FontName")?;
    let mut at = marker + b"/FontName".len();
    while at < clear.len() && clear[at].is_ascii_whitespace() {
        at += 1;
    }
    if clear.get(at) != Some(&b'/') {
        return None;
    }
    let start = at;
    at += 1;
    while at < clear.len() && !is_delimiter(clear[at]) {
        at += 1;
    }
    if at == start + 1 {
        return None;
    }
    let mut out = Vec::with_capacity(clear.len() + new_name.len());
    out.extend_from_slice(&clear[..start]);
    out.push(b'/');
    out.extend_from_slice(new_name.as_bytes());
    out.extend_from_slice(&clear[at..]);
    Some(out)
}

fn patch_encoding(clear: &[u8], used: &BTreeMap<u32, Vec<u8>>) -> Option<Vec<u8>> {
    let marker = find(clear, b"/Encoding")?;
    let def_start = find_def_token(clear, marker + b"/Encoding".len())?;
    let def_end = def_start + 3;
    let mut out = Vec::with_capacity(clear.len());
    out.extend_from_slice(&clear[..marker]);
    out.extend_from_slice(b"/Encoding 256 array\n0 1 255 {1 index exch /.notdef put} for\n");
    for (code, name) in used {
        out.extend_from_slice(format!("dup {code} /").as_bytes());
        out.extend_from_slice(name);
        out.extend_from_slice(b" put\n");
    }
    out.extend_from_slice(b"readonly def");
    out.extend_from_slice(&clear[def_end..]);
    Some(out)
}

fn find_def_token(data: &[u8], mut at: usize) -> Option<usize> {
    while at < data.len() {
        match data[at] {
            b'%' => {
                while at < data.len() && data[at] != b'\n' {
                    at += 1;
                }
            }
            b'(' => {
                let mut depth = 1usize;
                at += 1;
                while at < data.len() && depth > 0 {
                    match data[at] {
                        b'\\' => at = (at + 2).min(data.len()),
                        b'(' => {
                            depth += 1;
                            at += 1;
                        }
                        b')' => {
                            depth -= 1;
                            at += 1;
                        }
                        _ => at += 1,
                    }
                }
            }
            byte if byte.is_ascii_whitespace() || is_delimiter(byte) => at += 1,
            _ => {
                let start = at;
                while at < data.len()
                    && !data[at].is_ascii_whitespace()
                    && !is_delimiter(data[at])
                {
                    at += 1;
                }
                if &data[start..at] == b"def" {
                    return Some(start);
                }
                if at == start {
                    at += 1;
                }
            }
        }
    }
    None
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

/// The Type 1 eexec/charstring cipher, decrypting ciphertext to plaintext.
fn decrypt(data: &[u8], key: u16) -> Vec<u8> {
    let mut register = key;
    data.iter()
        .map(|&cipher| {
            let plain = cipher ^ (register >> 8) as u8;
            register = u16::from(cipher)
                .wrapping_add(register)
                .wrapping_mul(52_845)
                .wrapping_add(22_719);
            plain
        })
        .collect()
}

/// The inverse of [`decrypt`], encrypting plaintext to ciphertext.
fn encrypt(data: &[u8], key: u16) -> Vec<u8> {
    let mut register = key;
    data.iter()
        .map(|&plain| {
            let cipher = plain ^ (register >> 8) as u8;
            register = u16::from(cipher)
                .wrapping_add(register)
                .wrapping_mul(52_845)
                .wrapping_add(22_719);
            cipher
        })
        .collect()
}

struct Cursor<'a> {
    data: &'a [u8],
    at: usize,
}

impl<'a> Cursor<'a> {
    fn new(data: &'a [u8], at: usize) -> Cursor<'a> {
        Cursor { data, at }
    }

    fn at_end(&self) -> bool {
        self.at >= self.data.len()
    }

    fn peek(&self) -> Option<u8> {
        self.data.get(self.at).copied()
    }

    fn skip(&mut self) {
        while let Some(&byte) = self.data.get(self.at) {
            if byte == b'%' {
                while let Some(&c) = self.data.get(self.at) {
                    self.at += 1;
                    if c == b'\n' {
                        break;
                    }
                }
            } else if byte.is_ascii_whitespace() || byte == 0x0c {
                self.at += 1;
            } else {
                break;
            }
        }
    }

    fn word(&mut self) -> Option<&'a [u8]> {
        self.skip();
        let start = self.at;
        while let Some(&byte) = self.data.get(self.at) {
            if is_delimiter(byte) {
                break;
            }
            self.at += 1;
        }
        if self.at > start {
            return Some(&self.data[start..self.at]);
        }
        if !self.at_end() {
            self.at += 1;
        }
        None
    }

    fn name(&mut self) -> Option<&'a [u8]> {
        self.skip();
        if self.data.get(self.at) != Some(&b'/') {
            if !self.at_end() {
                self.at += 1;
            }
            return None;
        }
        self.at += 1;
        let start = self.at;
        while let Some(&byte) = self.data.get(self.at) {
            if is_delimiter(byte) {
                break;
            }
            self.at += 1;
        }
        Some(&self.data[start..self.at])
    }

    fn int(&mut self) -> Option<i32> {
        let word = self.word()?;
        core::str::from_utf8(word).ok()?.trim().parse().ok()
    }

    fn bytes(&mut self, len: usize) -> Option<&'a [u8]> {
        if self.data.get(self.at).is_some_and(u8::is_ascii_whitespace) {
            self.at += 1;
        }
        let start = self.at;
        let body = self.data.get(start..start.checked_add(len)?)?;
        self.at = start + len;
        Some(body)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cipher_round_trips() {
        let plain = b"a Type 1 private dictionary";
        let encrypted = encrypt(plain, EEXEC_KEY);
        assert_ne!(encrypted, plain);
        assert_eq!(decrypt(&encrypted, EEXEC_KEY), plain);
    }
}
