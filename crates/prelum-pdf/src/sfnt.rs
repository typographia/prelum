//! sfnt container subsetting: TrueType `glyf`/`loca` and CFF programs.
//!
//! Subsetting is glyph-id preserving: `.notdef` and the used glyph ids keep
//! their positions in the font, while the glyph data of every unused id
//! becomes empty.  That keeps `/Identity-H`, `/CIDToGIDMap /Identity`, `/W`
//! and `/ToUnicode` naming the same glyph ids; only the embedded program
//! shrinks.  For TrueType, composite glyphs pull their component glyphs into
//! the kept set so no used glyph points at an emptied component.  For CFF,
//! the Top DICT, private dictionary and subroutines are kept intact and only
//! the CharStrings INDEX is rebuilt, with the Top DICT offsets updated to the
//! new layout; CID-keyed CFF (which would need CID remapping) is left for the
//! whole-program fallback.
//!
//! The sfnt container is rebuilt with its directory sorted by tag and fresh
//! table checksums and `head.checkSumAdjustment`.  Optional tables the PDF
//! reader does not need for Identity-H (`cmap`, layout tables, DSIG) are
//! dropped; `OS/2`, `name`, `post` and TrueType hinting tables are kept when
//! present.

use std::collections::{BTreeSet, VecDeque};
use std::ops::Range;

use crate::opentype::OpenTypeFlavor;

/// One table in an sfnt directory.
pub(crate) struct TableEntry {
    pub(crate) tag: [u8; 4],
    pub(crate) range: Range<usize>,
}

pub(crate) fn u16_at(data: &[u8], at: usize) -> Option<u16> {
    let bytes = data.get(at..at + 2)?;
    Some(u16::from_be_bytes([bytes[0], bytes[1]]))
}

pub(crate) fn i16_at(data: &[u8], at: usize) -> Option<i16> {
    let bytes = data.get(at..at + 2)?;
    Some(i16::from_be_bytes([bytes[0], bytes[1]]))
}

pub(crate) fn u32_at(data: &[u8], at: usize) -> Option<u32> {
    let bytes = data.get(at..at + 4)?;
    Some(u32::from_be_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]))
}

/// Read the sfnt table directory, validating that every table lies inside
/// the file.
pub(crate) fn directory(data: &[u8]) -> Option<Vec<TableEntry>> {
    let version = data.get(..4)?;
    if !matches!(version, [0, 1, 0, 0] | b"OTTO" | b"true" | b"typ1") {
        return None;
    }
    let count = usize::from(u16_at(data, 4)?);
    let directory_end = 12usize.checked_add(count.checked_mul(16)?)?;
    if directory_end > data.len() {
        return None;
    }
    let mut tables = Vec::with_capacity(count);
    for index in 0..count {
        let at = 12 + 16 * index;
        let tag: [u8; 4] = data.get(at..at + 4)?.try_into().ok()?;
        let offset = usize::try_from(u32_at(data, at + 8)?).ok()?;
        let length = usize::try_from(u32_at(data, at + 12)?).ok()?;
        let end = offset.checked_add(length)?;
        if end > data.len() {
            return None;
        }
        tables.push(TableEntry {
            tag,
            range: offset..end,
        });
    }
    Some(tables)
}

fn range_of(tables: &[TableEntry], tag: &[u8; 4]) -> Option<Range<usize>> {
    tables
        .iter()
        .find(|entry| &entry.tag == tag)
        .map(|entry| entry.range.clone())
}

pub(crate) fn bytes_of<'a>(
    data: &'a [u8],
    tables: &[TableEntry],
    tag: &[u8; 4],
) -> Option<&'a [u8]> {
    let range = range_of(tables, tag)?;
    data.get(range)
}

pub(crate) fn subset(
    data: &[u8],
    flavor: OpenTypeFlavor,
    used: &BTreeSet<u16>,
) -> Option<Vec<u8>> {
    match flavor {
        OpenTypeFlavor::Cff => subset_cff(data, used),
        OpenTypeFlavor::TrueType => subset_truetype(data, used),
    }
}

/// The checksum of one table: big-endian u32 words, the last padded with
/// zeros to a word boundary.
fn table_checksum(data: &[u8]) -> u32 {
    let mut sum = 0u32;
    let mut at = 0usize;
    while at < data.len() {
        let mut word = [0u8; 4];
        let take = (data.len() - at).min(4);
        word[..take].copy_from_slice(&data[at..at + take]);
        sum = sum.wrapping_add(u32::from_be_bytes(word));
        at += 4;
    }
    sum
}

/// Build an sfnt from `tables`, sorting the directory and fixing table
/// checksums and `head.checkSumAdjustment`.
fn build(version: [u8; 4], mut tables: Vec<([u8; 4], Vec<u8>)>) -> Option<Vec<u8>> {
    if tables.is_empty() {
        return None;
    }
    tables.sort_by_key(|table| table.0);
    if tables.windows(2).any(|pair| pair[0].0 == pair[1].0) {
        return None;
    }
    let head_index = tables.iter().position(|(tag, _)| tag == b"head");
    if let Some(index) = head_index {
        let head = &mut tables[index].1;
        if head.len() < 54 {
            return None;
        }
        head[8..12].copy_from_slice(&[0, 0, 0, 0]);
    }
    let count = u16::try_from(tables.len()).ok()?;
    let mut entry_selector = 0u32;
    let mut power = 1usize;
    while power * 2 <= tables.len() {
        power *= 2;
        entry_selector += 1;
    }
    let search_range = u16::try_from(power.checked_mul(16)?).ok()?;
    let range_shift = u16::try_from(
        tables
            .len()
            .checked_mul(16)?
            .checked_sub(usize::from(search_range))?,
    )
    .ok()?;
    let header_len = 12usize.checked_add(tables.len().checked_mul(16)?)?;
    let mut offsets = Vec::with_capacity(tables.len());
    let mut checksums = Vec::with_capacity(tables.len());
    let mut cursor = header_len;
    for (_, bytes) in &tables {
        offsets.push(u32::try_from(cursor).ok()?);
        checksums.push(table_checksum(bytes));
        let padded = bytes.len().checked_add(3)? & !3;
        cursor = cursor.checked_add(padded)?;
    }
    let mut out = Vec::with_capacity(cursor);
    out.extend_from_slice(&version);
    out.extend_from_slice(&count.to_be_bytes());
    out.extend_from_slice(&search_range.to_be_bytes());
    out.extend_from_slice(&u16::try_from(entry_selector).ok()?.to_be_bytes());
    out.extend_from_slice(&range_shift.to_be_bytes());
    for ((tag, bytes), (&offset, &checksum)) in
        tables.iter().zip(offsets.iter().zip(checksums.iter()))
    {
        out.extend_from_slice(tag);
        out.extend_from_slice(&checksum.to_be_bytes());
        out.extend_from_slice(&offset.to_be_bytes());
        out.extend_from_slice(&u32::try_from(bytes.len()).ok()?.to_be_bytes());
    }
    for (index, (_, bytes)) in tables.iter().enumerate() {
        if out.len() != offsets[index] as usize {
            return None;
        }
        out.extend_from_slice(bytes);
        while out.len() % 4 != 0 {
            out.push(0);
        }
    }
    if out.len() != cursor {
        return None;
    }
    if let Some(index) = head_index {
        let total = out.chunks_exact(4).fold(0u32, |sum, chunk| {
            sum.wrapping_add(u32::from_be_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]))
        });
        let adjustment = 0xB1B0_AFBAu32.wrapping_sub(total);
        let at = usize::try_from(offsets[index]).ok()?.checked_add(8)?;
        out.get_mut(at..at + 4)?
            .copy_from_slice(&adjustment.to_be_bytes());
    }
    Some(out)
}

fn loca_offsets(loca: &[u8], num_glyphs: usize, format: i16) -> Option<Vec<usize>> {
    let count = num_glyphs.checked_add(1)?;
    if format == 0 {
        if loca.len() < count.checked_mul(2)? {
            return None;
        }
        let mut offsets = Vec::with_capacity(count);
        for index in 0..count {
            offsets.push(
                usize::from(u16_at(loca, index * 2)?).checked_mul(2)?,
            );
        }
        Some(offsets)
    } else if format == 1 {
        if loca.len() < count.checked_mul(4)? {
            return None;
        }
        let mut offsets = Vec::with_capacity(count);
        for index in 0..count {
            offsets.push(usize::try_from(u32_at(loca, index * 4)?).ok()?);
        }
        Some(offsets)
    } else {
        None
    }
}

/// The component glyph ids of a composite glyph, in order.
fn composite_components(glyph: &[u8]) -> Option<Vec<u16>> {
    let mut components = Vec::new();
    let mut at = 10usize;
    let mut have_instructions = false;
    loop {
        let flags = u16_at(glyph, at)?;
        let component = u16_at(glyph, at + 2)?;
        have_instructions |= flags & 0x0100 != 0;
        at = at.checked_add(4)?;
        at = at.checked_add(if flags & 0x0001 != 0 { 4 } else { 2 })?;
        at = at.checked_add(if flags & 0x0008 != 0 {
            2
        } else if flags & 0x0040 != 0 {
            4
        } else if flags & 0x0080 != 0 {
            8
        } else {
            0
        })?;
        if at > glyph.len() {
            return None;
        }
        components.push(component);
        if flags & 0x0020 == 0 {
            break;
        }
    }
    if have_instructions {
        let length = usize::from(u16_at(glyph, at)?);
        at = at.checked_add(2)?.checked_add(length)?;
        if at > glyph.len() {
            return None;
        }
    }
    Some(components)
}

fn subset_truetype(data: &[u8], used: &BTreeSet<u16>) -> Option<Vec<u8>> {
    let tables = directory(data)?;
    let head = bytes_of(data, &tables, b"head")?;
    if head.len() < 54 {
        return None;
    }
    let index_to_loc_format = i16_at(head, 50)?;
    if index_to_loc_format != 0 && index_to_loc_format != 1 {
        return None;
    }
    let maxp = bytes_of(data, &tables, b"maxp")?;
    let num_glyphs = usize::from(u16_at(maxp, 4)?);
    if num_glyphs == 0 {
        return None;
    }
    let loca = bytes_of(data, &tables, b"loca")?;
    let glyf = bytes_of(data, &tables, b"glyf")?;
    let offsets = loca_offsets(loca, num_glyphs, index_to_loc_format)?;
    if offsets.len() != num_glyphs + 1 {
        return None;
    }
    if offsets.windows(2).any(|pair| pair[0] > pair[1]) {
        return None;
    }
    if offsets[offsets.len() - 1] > glyf.len() {
        return None;
    }

    let mut keep: BTreeSet<u16> = BTreeSet::new();
    keep.insert(0);
    for &gid in used {
        if usize::from(gid) >= num_glyphs {
            return None;
        }
        keep.insert(gid);
    }
    let mut queue: VecDeque<u16> = keep.iter().copied().collect();
    while let Some(gid) = queue.pop_front() {
        let index = usize::from(gid);
        let glyph = glyf.get(offsets[index]..offsets[index + 1])?;
        if glyph.is_empty() {
            continue;
        }
        if glyph.len() < 10 {
            return None;
        }
        let contours = i16_at(glyph, 0)?;
        if contours >= 0 {
            continue;
        }
        if contours != -1 {
            return None;
        }
        for component in composite_components(glyph)? {
            if usize::from(component) >= num_glyphs {
                return None;
            }
            if keep.insert(component) {
                queue.push_back(component);
            }
        }
    }

    let mut new_glyf = Vec::new();
    let mut new_offsets = Vec::with_capacity(num_glyphs + 1);
    for index in 0..num_glyphs {
        new_offsets.push(u32::try_from(new_glyf.len()).ok()?);
        if !keep.contains(&u16::try_from(index).ok()?) {
            continue;
        }
        let slice = glyf.get(offsets[index]..offsets[index + 1])?;
        new_glyf.extend_from_slice(slice);
        while new_glyf.len() % 4 != 0 {
            new_glyf.push(0);
        }
    }
    new_offsets.push(u32::try_from(new_glyf.len()).ok()?);
    let use_short = index_to_loc_format == 0 && new_glyf.len() <= 0xFFFF * 2;
    let mut new_loca = Vec::new();
    if use_short {
        for &offset in &new_offsets {
            let half = u16::try_from(offset / 2).ok()?;
            new_loca.extend_from_slice(&half.to_be_bytes());
        }
    } else {
        for &offset in &new_offsets {
            new_loca.extend_from_slice(&offset.to_be_bytes());
        }
    }
    let mut new_head = head.to_vec();
    new_head[8..12].copy_from_slice(&[0, 0, 0, 0]);
    let loca_format: i16 = if use_short { 0 } else { 1 };
    new_head[50..52].copy_from_slice(&loca_format.to_be_bytes());

    let version: [u8; 4] = data.get(..4)?.try_into().ok()?;
    let mut out_tables = vec![
        (*b"head", new_head),
        (*b"hhea", bytes_of(data, &tables, b"hhea")?.to_vec()),
        (*b"hmtx", bytes_of(data, &tables, b"hmtx")?.to_vec()),
        (*b"maxp", maxp.to_vec()),
        (*b"loca", new_loca),
        (*b"glyf", new_glyf),
    ];
    for tag in [b"OS/2", b"name", b"post", b"cvt ", b"fpgm", b"prep", b"gasp"] {
        if let Some(bytes) = bytes_of(data, &tables, tag) {
            out_tables.push((*tag, bytes.to_vec()));
        }
    }
    let result = build(version, out_tables)?;
    directory(&result)?;
    Some(result)
}

const CFF_OP_CHARSET: u32 = 15;
const CFF_OP_ENCODING: u32 = 16;
const CFF_OP_CHARSTRINGS: u32 = 17;
const CFF_OP_PRIVATE: u32 = 18;
const CFF_OP_SUBRS: u32 = 19;
const CFF_OP_ROS: u32 = 0x0C1E;
const CFF_OP_FDARRAY: u32 = 0x0C24;
const CFF_OP_FDSELECT: u32 = 0x0C25;

struct DictOperand {
    raw: Vec<u8>,
    int: Option<i32>,
}

struct DictEntry {
    op: u32,
    operands: Vec<DictOperand>,
}

fn dict_number(data: &[u8], at: usize) -> Option<(Option<i32>, usize)> {
    let byte = *data.get(at)?;
    match byte {
        28 => {
            let bytes = data.get(at + 1..at + 3)?;
            Some((
                Some(i32::from(i16::from_be_bytes([bytes[0], bytes[1]]))),
                at + 3,
            ))
        }
        29 => {
            let bytes = data.get(at + 1..at + 5)?;
            Some((
                Some(i32::from_be_bytes([bytes[0], bytes[1], bytes[2], bytes[3]])),
                at + 5,
            ))
        }
        30 => {
            let mut cursor = at + 1;
            loop {
                let byte = *data.get(cursor)?;
                cursor += 1;
                if byte >> 4 == 0x0F || byte & 0x0F == 0x0F {
                    break;
                }
            }
            Some((None, cursor))
        }
        32..=246 => Some((Some(i32::from(byte) - 139), at + 1)),
        247..=250 => {
            let next = *data.get(at + 1)?;
            Some((
                Some((i32::from(byte) - 247) * 256 + i32::from(next) + 108),
                at + 2,
            ))
        }
        251..=254 => {
            let next = *data.get(at + 1)?;
            Some((
                Some(-(i32::from(byte) - 251) * 256 - i32::from(next) - 108),
                at + 2,
            ))
        }
        _ => None,
    }
}

fn parse_dict(data: &[u8]) -> Option<Vec<DictEntry>> {
    let mut entries = Vec::new();
    let mut operands: Vec<DictOperand> = Vec::new();
    let mut at = 0usize;
    while at < data.len() {
        let start = at;
        let byte = *data.get(at)?;
        if byte >= 32 || matches!(byte, 28..=30) {
            let (int, next) = dict_number(data, start)?;
            if next <= start || next > data.len() {
                return None;
            }
            operands.push(DictOperand {
                raw: data[start..next].to_vec(),
                int,
            });
            at = next;
        } else if byte == 12 {
            let second = *data.get(at + 1)?;
            at += 2;
            entries.push(DictEntry {
                op: 0x0C00 | u32::from(second),
                operands: std::mem::take(&mut operands),
            });
        } else if byte < 22 {
            at += 1;
            entries.push(DictEntry {
                op: u32::from(byte),
                operands: std::mem::take(&mut operands),
            });
        } else {
            return None;
        }
    }
    if !operands.is_empty() {
        return None;
    }
    Some(entries)
}

fn dict_int(entries: &[DictEntry], operator: u32, index: usize) -> Option<i32> {
    entries
        .iter()
        .find(|entry| entry.op == operator)?
        .operands
        .get(index)?
        .int
}

/// Rebuild a DICT, replacing the operands named in `patches` with a fixed
/// five-byte integer encoding so the rebuilt DICT's length does not depend on
/// the offsets it carries.
fn build_dict(entries: &[DictEntry], patches: &[(u32, usize, i32)]) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    for entry in entries {
        let patch = patches.iter().find(|(op, _, _)| *op == entry.op);
        for (index, operand) in entry.operands.iter().enumerate() {
            if let Some((_, operand_index, value)) = patch {
                if *operand_index == index {
                    out.push(29);
                    out.extend_from_slice(&value.to_be_bytes());
                    continue;
                }
            }
            out.extend_from_slice(&operand.raw);
        }
        if entry.op >= 0x0C00 {
            out.push(12);
            out.push(u8::try_from(entry.op & 0xFF).ok()?);
        } else {
            out.push(u8::try_from(entry.op).ok()?);
        }
    }
    Some(out)
}

fn read_index(data: &[u8], at: usize) -> Option<(Vec<Range<usize>>, usize)> {
    let count = usize::from(u16_at(data, at)?);
    if count == 0 {
        return Some((Vec::new(), at.checked_add(2)?));
    }
    let off_size = usize::from(*data.get(at + 2)?);
    if !(1..=4).contains(&off_size) {
        return None;
    }
    let offsets_at = at.checked_add(3)?;
    let data_at = offsets_at.checked_add((count + 1).checked_mul(off_size)?)?;
    let mut offsets = Vec::with_capacity(count + 1);
    for item in 0..=count {
        let start = offsets_at.checked_add(item.checked_mul(off_size)?)?;
        let bytes = data.get(start..start.checked_add(off_size)?)?;
        let mut value = 0usize;
        for &byte in bytes {
            value = (value << 8) | usize::from(byte);
        }
        offsets.push(value);
    }
    if offsets[0] != 1 || offsets.windows(2).any(|pair| pair[0] > pair[1]) {
        return None;
    }
    let last = *offsets.last()?;
    let end = data_at.checked_add(last.checked_sub(1)?)?;
    if end > data.len() {
        return None;
    }
    let items = (0..count)
        .map(|item| {
            let start = data_at + offsets[item] - 1;
            let end = data_at + offsets[item + 1] - 1;
            start..end
        })
        .collect();
    Some((items, end))
}

fn build_index(items: &[&[u8]]) -> Option<Vec<u8>> {
    let count = u16::try_from(items.len()).ok()?;
    let mut out = Vec::new();
    out.extend_from_slice(&count.to_be_bytes());
    if items.is_empty() {
        return Some(out);
    }
    let mut total = 1usize;
    for item in items {
        total = total.checked_add(item.len())?;
    }
    let off_size = if total <= 0xFF {
        1
    } else if total <= 0xFFFF {
        2
    } else if total <= 0xFF_FFFF {
        3
    } else {
        4
    };
    if total > 0xFFFF_FFFF {
        return None;
    }
    out.push(u8::try_from(off_size).ok()?);
    let write_offset = |out: &mut Vec<u8>, value: u32, size: usize| {
        let bytes = value.to_be_bytes();
        out.extend_from_slice(&bytes[4 - size..]);
    };
    write_offset(&mut out, 1, off_size);
    let mut offset = 1u32;
    for item in items {
        offset = offset.checked_add(u32::try_from(item.len()).ok()?)?;
        write_offset(&mut out, offset, off_size);
    }
    for item in items {
        out.extend_from_slice(item);
    }
    Some(out)
}

fn charset_end(data: &[u8], at: usize, count: usize) -> Option<usize> {
    let format = *data.get(at)?;
    let mut cursor = at.checked_add(1)?;
    match format {
        0 => {
            let entries = count.checked_sub(1)?;
            cursor = cursor.checked_add(entries.checked_mul(2)?)?;
            if cursor > data.len() {
                return None;
            }
            Some(cursor)
        }
        1 | 2 => {
            let mut seen = 1usize;
            while seen < count {
                cursor = cursor.checked_add(2)?;
                if cursor > data.len() {
                    return None;
                }
                let left = if format == 2 {
                    let bytes = data.get(cursor..cursor + 2)?;
                    cursor += 2;
                    usize::from(u16::from_be_bytes([bytes[0], bytes[1]]))
                } else {
                    let byte = *data.get(cursor)?;
                    cursor += 1;
                    usize::from(byte)
                };
                seen = seen.checked_add(1)?.checked_add(left)?;
                if seen > count {
                    return None;
                }
            }
            if cursor > data.len() {
                return None;
            }
            Some(cursor)
        }
        _ => None,
    }
}

fn encoding_end(data: &[u8], at: usize) -> Option<usize> {
    let format = *data.get(at)?;
    let base = format & 0x7F;
    let mut cursor = at.checked_add(1)?;
    match base {
        0 => {
            let count = usize::from(*data.get(cursor)?);
            cursor = cursor.checked_add(1)?.checked_add(count)?;
            if cursor > data.len() {
                return None;
            }
        }
        1 => {
            let ranges = usize::from(*data.get(cursor)?);
            cursor = cursor.checked_add(1)?;
            let mut covered = 0usize;
            for _ in 0..ranges {
                let first = *data.get(cursor)?;
                let left = *data.get(cursor + 1)?;
                cursor = cursor.checked_add(2)?;
                if u16::from(first) + u16::from(left) > 255 {
                    return None;
                }
                covered = covered.checked_add(usize::from(left) + 1)?;
            }
            if covered > 256 {
                return None;
            }
        }
        _ => return None,
    }
    if format & 0x80 != 0 {
        let supplements = usize::from(*data.get(cursor)?);
        cursor = cursor
            .checked_add(1)?
            .checked_add(supplements.checked_mul(3)?)?;
        if cursor > data.len() {
            return None;
        }
    }
    Some(cursor)
}

/// The Private DICT range plus its local Subrs INDEX (if any), which stays
/// adjacent so the private DICT's relative `Subrs` offset is still valid.
fn private_span(data: &[u8], start: usize, size: usize) -> Option<Range<usize>> {
    let end = start.checked_add(size)?;
    if end > data.len() {
        return None;
    }
    let entries = parse_dict(data.get(start..end)?)?;
    let mut span_end = end;
    if let Some(entry) = entries.iter().find(|entry| entry.op == CFF_OP_SUBRS) {
        let relative = usize::try_from(entry.operands.first()?.int?).ok()?;
        let subrs_at = start.checked_add(relative)?;
        let (_, subrs_end) = read_index(data, subrs_at)?;
        if subrs_end > data.len() {
            return None;
        }
        span_end = span_end.max(subrs_end);
    }
    Some(start..span_end)
}

fn ranges_disjoint(ranges: &[Range<usize>]) -> bool {
    let mut sorted = ranges.to_vec();
    sorted.sort_by_key(|range| (range.start, range.end));
    sorted.windows(2).all(|pair| pair[0].end <= pair[1].start)
}

fn check_cff(table: &[u8], num_glyphs: usize) -> Option<()> {
    if *table.first()? != 1 {
        return None;
    }
    let header_size = usize::from(*table.get(2)?);
    if header_size < 4 || header_size > table.len() {
        return None;
    }
    let (_, name_end) = read_index(table, header_size)?;
    let (top_items, top_end) = read_index(table, name_end)?;
    if top_items.len() != 1 {
        return None;
    }
    let (_, string_end) = read_index(table, top_end)?;
    let (_, gsubrs_end) = read_index(table, string_end)?;
    let top = parse_dict(table.get(top_items[0].clone())?)?;
    if top
        .iter()
        .any(|entry| matches!(entry.op, CFF_OP_ROS | CFF_OP_FDARRAY | CFF_OP_FDSELECT))
    {
        return None;
    }
    let charstrings_offset =
        usize::try_from(dict_int(&top, CFF_OP_CHARSTRINGS, 0)?).ok()?;
    if charstrings_offset < gsubrs_end {
        return None;
    }
    let (charstrings, charstrings_end) = read_index(table, charstrings_offset)?;
    if charstrings.len() != num_glyphs || charstrings_end > table.len() {
        return None;
    }
    if let Some(entry) = top.iter().find(|entry| entry.op == CFF_OP_CHARSET) {
        let offset = entry.operands.first()?.int?;
        if offset > 2 {
            let start = usize::try_from(offset).ok()?;
            if charset_end(table, start, num_glyphs)? > table.len() {
                return None;
            }
        }
    }
    if let Some(entry) = top.iter().find(|entry| entry.op == CFF_OP_ENCODING) {
        let offset = entry.operands.first()?.int?;
        if offset > 1 {
            let start = usize::try_from(offset).ok()?;
            if encoding_end(table, start)? > table.len() {
                return None;
            }
        }
    }
    if let Some(entry) = top.iter().find(|entry| entry.op == CFF_OP_PRIVATE) {
        if entry.operands.len() != 2 {
            return None;
        }
        let size = usize::try_from(entry.operands[0].int?).ok()?;
        let start = usize::try_from(entry.operands[1].int?).ok()?;
        if private_span(table, start, size)?.end > table.len() {
            return None;
        }
    }
    Some(())
}

fn subset_cff(data: &[u8], used: &BTreeSet<u16>) -> Option<Vec<u8>> {
    let tables = directory(data)?;
    let cff = bytes_of(data, &tables, b"CFF ")?;
    let head = bytes_of(data, &tables, b"head")?;
    if head.len() < 54 {
        return None;
    }
    let maxp = bytes_of(data, &tables, b"maxp")?;
    let num_glyphs = usize::from(u16_at(maxp, 4)?);
    if num_glyphs == 0 || num_glyphs > usize::from(u16::MAX) {
        return None;
    }
    if *cff.first()? != 1 {
        return None;
    }
    let header_size = usize::from(*cff.get(2)?);
    if header_size < 4 || header_size > cff.len() {
        return None;
    }
    let header = cff.get(..header_size)?.to_vec();
    let (_, name_end) = read_index(cff, header_size)?;
    let name_range = header_size..name_end;
    let (top_items, top_end) = read_index(cff, name_end)?;
    if top_items.len() != 1 {
        return None;
    }
    let (_, string_end) = read_index(cff, top_end)?;
    let string_range = top_end..string_end;
    let (_, gsubrs_end) = read_index(cff, string_end)?;
    let gsubrs_range = string_end..gsubrs_end;
    let top_dict = parse_dict(cff.get(top_items[0].clone())?)?;
    if top_dict
        .iter()
        .any(|entry| matches!(entry.op, CFF_OP_ROS | CFF_OP_FDARRAY | CFF_OP_FDSELECT))
    {
        return None;
    }

    let charstrings_offset =
        usize::try_from(dict_int(&top_dict, CFF_OP_CHARSTRINGS, 0)?).ok()?;
    if charstrings_offset < gsubrs_end {
        return None;
    }
    let (charstring_items, charstrings_end) = read_index(cff, charstrings_offset)?;
    if charstring_items.len() != num_glyphs || charstrings_end > cff.len() {
        return None;
    }
    let charstrings_range = charstrings_offset..charstrings_end;

    let mut keep = BTreeSet::new();
    keep.insert(0u16);
    for &gid in used {
        if usize::from(gid) >= num_glyphs {
            return None;
        }
        keep.insert(gid);
    }

    let charset_range = match top_dict
        .iter()
        .find(|entry| entry.op == CFF_OP_CHARSET)
    {
        Some(entry) => {
            let offset = entry.operands.first()?.int?;
            if offset <= 2 {
                None
            } else {
                let start = usize::try_from(offset).ok()?;
                if start < gsubrs_end {
                    return None;
                }
                let end = charset_end(cff, start, num_glyphs)?;
                if end > cff.len() {
                    return None;
                }
                Some(start..end)
            }
        }
        None => None,
    };
    let encoding_range = match top_dict
        .iter()
        .find(|entry| entry.op == CFF_OP_ENCODING)
    {
        Some(entry) => {
            let offset = entry.operands.first()?.int?;
            if offset <= 1 {
                None
            } else {
                let start = usize::try_from(offset).ok()?;
                if start < gsubrs_end {
                    return None;
                }
                let end = encoding_end(cff, start)?;
                if end > cff.len() {
                    return None;
                }
                Some(start..end)
            }
        }
        None => None,
    };
    let private_range = match top_dict
        .iter()
        .find(|entry| entry.op == CFF_OP_PRIVATE)
    {
        Some(entry) => {
            if entry.operands.len() != 2 {
                return None;
            }
            let size = usize::try_from(entry.operands[0].int?).ok()?;
            let start = usize::try_from(entry.operands[1].int?).ok()?;
            if start < gsubrs_end {
                return None;
            }
            let range = private_span(cff, start, size)?;
            if range.end > cff.len() {
                return None;
            }
            Some(range)
        }
        None => None,
    };

    let mut blocks = vec![charstrings_range.clone()];
    if let Some(range) = &charset_range {
        blocks.push(range.clone());
    }
    if let Some(range) = &encoding_range {
        blocks.push(range.clone());
    }
    if let Some(range) = &private_range {
        if !range.is_empty() {
            blocks.push(range.clone());
        }
    }
    if !ranges_disjoint(&blocks) {
        return None;
    }

    let mut kept_items: Vec<Vec<u8>> = Vec::with_capacity(num_glyphs);
    for (index, range) in charstring_items.iter().enumerate() {
        let gid = u16::try_from(index).ok()?;
        let bytes = if keep.contains(&gid) {
            cff.get(range.clone())?.to_vec()
        } else {
            vec![14u8]
        };
        kept_items.push(bytes);
    }
    let kept_slices: Vec<&[u8]> = kept_items.iter().map(Vec::as_slice).collect();
    let new_charstrings = build_index(&kept_slices)?;

    let charset_bytes = charset_range.as_ref().map(|range| cff[range.clone()].to_vec());
    let encoding_bytes = encoding_range
        .as_ref()
        .map(|range| cff[range.clone()].to_vec());
    let private_bytes = private_range.as_ref().map(|range| cff[range.clone()].to_vec());
    let name_bytes = cff[name_range].to_vec();
    let string_bytes = cff[string_range].to_vec();
    let gsubrs_bytes = cff[gsubrs_range].to_vec();

    let mut patch_ops: Vec<(u32, usize)> = vec![(CFF_OP_CHARSTRINGS, 0)];
    if charset_bytes.is_some() {
        patch_ops.push((CFF_OP_CHARSET, 0));
    }
    if encoding_bytes.is_some() {
        patch_ops.push((CFF_OP_ENCODING, 0));
    }
    if private_bytes.is_some() {
        patch_ops.push((CFF_OP_PRIVATE, 1));
    }
    for &(op, index) in &patch_ops {
        let entry = top_dict.iter().find(|entry| entry.op == op)?;
        entry.operands.get(index).and_then(|operand| operand.int)?;
    }

    let placeholder_patches: Vec<(u32, usize, i32)> =
        patch_ops.iter().map(|&(op, index)| (op, index, 0)).collect();
    let placeholder_top = build_dict(&top_dict, &placeholder_patches)?;
    let placeholder_index = build_index(&[placeholder_top.as_slice()])?;
    let base = header
        .len()
        .checked_add(name_bytes.len())?
        .checked_add(placeholder_index.len())?
        .checked_add(string_bytes.len())?
        .checked_add(gsubrs_bytes.len())?;
    let mut cursor = base;
    let mut charset_offset = None;
    if let Some(bytes) = &charset_bytes {
        charset_offset = Some(cursor);
        cursor = cursor.checked_add(bytes.len())?;
    }
    let mut encoding_offset = None;
    if let Some(bytes) = &encoding_bytes {
        encoding_offset = Some(cursor);
        cursor = cursor.checked_add(bytes.len())?;
    }
    let charstrings_offset_new = cursor;
    cursor = cursor.checked_add(new_charstrings.len())?;
    let mut private_offset = None;
    if let Some(bytes) = &private_bytes {
        private_offset = Some(cursor);
        cursor = cursor.checked_add(bytes.len())?;
    }
    if cursor > i32::MAX as usize {
        return None;
    }
    let mut patches = vec![(
        CFF_OP_CHARSTRINGS,
        0,
        i32::try_from(charstrings_offset_new).ok()?,
    )];
    if let Some(offset) = charset_offset {
        patches.push((CFF_OP_CHARSET, 0, i32::try_from(offset).ok()?));
    }
    if let Some(offset) = encoding_offset {
        patches.push((CFF_OP_ENCODING, 0, i32::try_from(offset).ok()?));
    }
    if let Some(offset) = private_offset {
        patches.push((CFF_OP_PRIVATE, 1, i32::try_from(offset).ok()?));
    }
    let top_bytes = build_dict(&top_dict, &patches)?;
    let top_index = build_index(&[top_bytes.as_slice()])?;
    if top_index.len() != placeholder_index.len() {
        return None;
    }
    let mut new_cff = Vec::with_capacity(cursor);
    new_cff.extend_from_slice(&header);
    new_cff.extend_from_slice(&name_bytes);
    new_cff.extend_from_slice(&top_index);
    new_cff.extend_from_slice(&string_bytes);
    new_cff.extend_from_slice(&gsubrs_bytes);
    if let Some(bytes) = &charset_bytes {
        new_cff.extend_from_slice(bytes);
    }
    if let Some(bytes) = &encoding_bytes {
        new_cff.extend_from_slice(bytes);
    }
    new_cff.extend_from_slice(&new_charstrings);
    if let Some(bytes) = &private_bytes {
        new_cff.extend_from_slice(bytes);
    }
    if new_cff.len() != cursor {
        return None;
    }
    check_cff(&new_cff, num_glyphs)?;

    let version: [u8; 4] = data.get(..4)?.try_into().ok()?;
    let mut out_tables = vec![
        (*b"CFF ", new_cff),
        (*b"head", head.to_vec()),
        (*b"hhea", bytes_of(data, &tables, b"hhea")?.to_vec()),
        (*b"hmtx", bytes_of(data, &tables, b"hmtx")?.to_vec()),
        (*b"maxp", maxp.to_vec()),
    ];
    for tag in [b"OS/2", b"name", b"post"] {
        if let Some(bytes) = bytes_of(data, &tables, tag) {
            out_tables.push((*tag, bytes.to_vec()));
        }
    }
    let result = build(version, out_tables)?;
    directory(&result)?;
    Some(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn checksum_pads_to_a_word() {
        assert_eq!(table_checksum(&[0, 0, 0, 1]), 1);
        assert_eq!(table_checksum(&[1]), 0x0100_0000);
        assert_eq!(table_checksum(&[1, 2, 3]), 0x0102_0300);
    }

    #[test]
    fn cff_dict_operands_round_trip() {
        let mut raw = Vec::new();
        raw.push(29);
        raw.extend_from_slice(&300i32.to_be_bytes());
        raw.push(CFF_OP_CHARSTRINGS as u8);
        let entries = parse_dict(&raw).expect("a DICT");
        assert_eq!(dict_int(&entries, CFF_OP_CHARSTRINGS, 0), Some(300));
        let rebuilt = build_dict(&entries, &[(CFF_OP_CHARSTRINGS, 0, 400)]).expect("rebuilt");
        let entries = parse_dict(&rebuilt).expect("reparsed");
        assert_eq!(dict_int(&entries, CFF_OP_CHARSTRINGS, 0), Some(400));
    }

    #[test]
    fn index_round_trips() {
        let items: Vec<&[u8]> = vec![b"", b"a", &[0u8; 300][..]];
        let index = build_index(&items).expect("an INDEX");
        let (ranges, end) = read_index(&index, 0).expect("the INDEX reads back");
        assert_eq!(end, index.len());
        assert_eq!(ranges.len(), items.len());
        for (range, item) in ranges.iter().zip(&items) {
            assert_eq!(&index[range.clone()], *item);
        }
    }

    #[test]
    fn unsafe_or_malformed_programs_are_refused() {
        let used = BTreeSet::from([1u16]);
        assert!(subset_cff(&[], &used).is_none());
        assert!(subset_cff(&[1, 0, 4, 2], &used).is_none());
        let sfnt = build(*b"OTTO", vec![(*b"head", vec![0u8; 54])]).expect("a minimal sfnt");
        assert!(subset_truetype(&sfnt, &used).is_none());
        assert!(subset_cff(&sfnt, &used).is_none());
    }

    #[test]
    fn cid_keyed_cff_is_refused() {
        // Header, Name INDEX, Top DICT INDEX with ROS (12 30) and no Private.
        let mut cff = vec![1, 0, 4, 2];
        cff.extend_from_slice(&[0, 1, 1, 1, b'X']); // Name INDEX: one item "X"
        // Top DICT INDEX: one item, the ROS operator (12 30).
        cff.extend_from_slice(&[0, 1, 1, 1, 3, 12, 30]);
        // String INDEX (empty) and Global Subr INDEX (empty)
        cff.extend_from_slice(&[0, 0, 0, 0]);
        let tables = vec![
            (*b"head", vec![0u8; 54]),
            (*b"maxp", vec![0, 0, 0x50, 0, 0, 1]),
            (*b"CFF ", cff),
        ];
        let font = build(*b"OTTO", tables).expect("an sfnt");
        let used = BTreeSet::from([1u16]);
        assert!(subset_cff(&font, &used).is_none());
    }
}
