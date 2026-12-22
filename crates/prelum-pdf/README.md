# prelum-pdf

Part of [Prelum](https://github.com/typographia/prelum).

Licensed under MIT OR Apache-2.0.

`prelum-pdf` is the thin `Scene -> PDF` adapter: it owns scene geometry
(`sp -> bp`, one page flip), the `Fonts` seam over `prelum-scene`/`prelum-type1`,
and the content/resource mapping. It does not own a PDF object model, xref
writer, or raster decoder.

## Same-organisation reuse map

- **`torcular-syntax`** (`typographia/torcular-syntax`, rev
  `32d00380acef207583580c6649ad647c29be82ed`, facade over the
  `typographia/lopdf` fork rev `688a69082624eb6d21a3557da2ee0332bfb50c09`):
  used for `Document`, `Object`, `Dictionary`, `Stream`, `ObjectId`,
  `PdfVersion`, `SaveOptions`, the catalog/pages/page object graph, the
  classic xref table and trailer, and serialization. `src/object.rs` is only
  a thin constructor/helper layer over this API (no private xref or PDF
  serializer remains in Prelum).
- **`image`** (`typographia/image`, rev
  `e2894e28513fad229851a931538266640175c49a`, `default-features = false`,
  features `png`, `jpeg`): used for PNG decoding and alpha splitting. The
  fork's no-default-features build is pure Rust (no rayon/threading, no
  native/C codecs). JPEG stays a raw `DCTDecode` passthrough; the small
  header scan only extracts `Width`/`Height`/component count/Adobe CMYK flag
  that the PDF image dictionary needs (the generic `image` JPEG decoder maps
  CMYK headers to RGB, which would mislabel raw DCT bytes).
- **`torcular-write` / `torcular-content`** (inspected locally): their
  surfaces are read/editor or extraction oriented (`PdfWriter` takes an
  existing `PdfFile`; `torcular_content::images::page_images` decodes existing
  page XObjects; `torcular_content::font` subsetting and
  `create_subset_font*`/`to_unicode_cmap` are crate-private), so `prelum-pdf`
  does not depend on them just to emit. The M8c pieces that have no public
  Torcular seam are implemented here from the specifications rather than
  copied: `src/subset.rs` (Type 1 eexec/CharStrings subsetting, following the
  Type 1 spec and the RD/ND framing `prelum-type1` reads),
  `src/opentype.rs` (sfnt metadata and `/ToUnicode` CMap) and `src/sfnt.rs`
  (sfnt table directory/rebuild, TrueType `glyf`/`loca` subsetting and CFF
  CharStrings subsetting). Upstreaming a public subsetting/ToUnicode API in
  Torcular remains the intended long-term seam; annotations, outlines and
  metadata are emitted here over `torcular-syntax` objects instead of going
  through Torcular's editor modules.
- **`prelum-font-otf`** (dev-dependency only): the tests parse the subset
  CFF/TrueType programs with the same reader the CLI uses and compare
  outlines, advances and glyph names against the whole font, so a malformed
  subset or a lost composite component fails before the external tools run.
  `cargo test --locked` uses the workspace-patched crate; the library itself
  does not depend on it.
- **`prelum-scene` / `prelum-type1`**: scene ops, glyph outlines, Type 1
  program parsing and glyph-name/encoding authority stay in Prelum.
  `prelum_pdf::Fonts::type1_program` exposes a Type 1 program (file bytes plus
  effective encoding) and `open_type_program`/`open_type_glyph_id`/
  `open_type_glyph_name` expose an sfnt program plus its glyph-id and
  glyph-name authority. `src/font.rs` prepares the PDF inputs — PFB/PFA
  clear+binary payload, `Length1`/`Length2`, clear-text metadata (`FontName`,
  `FontBBox`, `ItalicAngle`), per-code widths/ink bounds, and the Type 1
  subset (used CharStrings and encoding codes only, re-encrypted, deterministic
  `<TAG>+Name`); `src/opentype.rs` reads only the sfnt header tables the
  descriptor needs and `src/sfnt.rs` keeps the glyph ids stable while dropping
  unused outline data.

## Current scope

- Object/page tree/content streams, resources, images, shadings, tiling
  patterns, soft masks, transparency groups, clips and multi-page output.
- Type 1 text is subset by default: only `.notdef` plus the glyphs the
  document used are kept, the eexec section is rebuilt and re-encrypted, the
  program's `/FontName` and `/Encoding` are rewritten to match, and the
  six-letter subset tag is a deterministic hash of the base name and used
  codes (`<TAG>+CMR10`). `Length1`/`Length2` describe the new stream.
  Programs the subsetter cannot safely rebuild (no `.notdef`, no clear-text
  `/FontName` or `/Encoding`, unusual CharStrings framing, a wanted glyph
  missing from the CharStrings) fall back to the whole program under its own
  name. The PDF font dictionary keeps `/FontFile`, `/FontDescriptor`,
  `/Encoding` differences for the kept codes, `/Widths` from the layout's
  `PlacedGlyph::advance`, and `TJ` adjustments that pin per-glyph offsets and
  advances. `pdftotext` maps the Differences glyph names; Type 1 gets no
  `/ToUnicode`.
- OpenType/TrueType text is embedded as a subset Type 0 font when the
  provider supplies `open_type_program` and glyph mappings: `/Encoding
  /Identity-H`, `/DescendantFonts` with `/CIDFontType0` + `/CIDSystemInfo` +
  `/FontFile3 << /Subtype /OpenType >>` for CFF outlines, or `/CIDFontType2` +
  `/FontFile2` + `/CIDToGIDMap /Identity` for TrueType outlines. The subset is
  glyph-id preserving: `.notdef` and the used glyph ids keep their positions
  (so `/W`, `/ToUnicode` and the content stream codes need no remapping),
  unused CFF CharStrings become a single `endchar` and unused `glyf` entries
  become empty `loca` slots. TrueType composite glyphs pull their component
  glyphs into the kept set; the sfnt container is rebuilt with sorted tables
  and fresh table checksums plus `head.checkSumAdjustment`. `cmap` and layout
  tables (`GSUB`/`GPOS`/...) are omitted for Identity-H; `head`, `hhea`,
  `hmtx`, `maxp`, `glyf`/`loca` or `CFF `, `OS/2`, `name`, `post` and
  TrueType hinting tables are kept. For CFF the Top DICT is rebuilt with
  fixed-width offset operands pointing at the re-emitted charset/encoding,
  CharStrings INDEX and Private DICT + local Subrs, while global Subrs,
  strings and charstring subroutine numbering stay untouched; the font stays
  an OpenType container with `/FontFile3 /Subtype /OpenType` (no bare
  `/CIDFontType0C`). The Type0, CIDFont and FontDescriptor names carry a
  deterministic six-letter tag (`<TAG>+Name`) hashed from the base name,
  flavor and used glyph ids.
  Unsupported programs fall back to the whole program under its original
  name: OS/2 `fsType` bit 8 forbids subsetting, a CFF is CID-keyed (ROS /
  FDArray / FDSelect), or the CFF/TrueType tables are outside the shapes the
  subsetter can safely rebuild (missing `.notdef`/required tables, malformed
  INDEX/DICT/charset or `loca`, unusual block layout, a used glyph out of
  range). `/W` comes from the layout advances keyed by glyph id, `/DW 1000`
  is written, and `/ToUnicode` maps each used glyph id to the Unicode text of
  its provider glyph name (`prelum_type1::unicode`, plus TeX `ff`/`fi`/`fl`/
  `ffi`/`ffl` spellings and `uniXXXX`/`uXXXXX`), in blocks of at most 100
  `beginbfchar` entries. Fonts whose OS/2 `fsType` forbids embedding or whose
  program is missing fall back to glyph outlines; fonts whose provider has no
  glyph names get no `/ToUnicode` map.
- Fonts without an embeddable program (virtual fonts or an unencoded code)
  fall back to glyph outlines.
- `write_with(scene, fonts, &WriteOptions, out)` adds the document controls:
  `compress` (deterministic FlateDecode over generated streams), `version`
  (PDF 1.0–1.7 and 2.0; default 1.7; others are `Error::InvalidVersion`),
  `metadata` (`/Info` Title/Author/Subject/Keywords/Creator; `Producer`
  stays constant, no dates or `/ID`), `language` (catalog `/Lang`),
  `annotations` (Link annotations: page `/Annots`, `/Subtype /Link`, `/Rect`
  in PDF user space, `/Border`, `/A << /S /URI /URI (...) >>` or explicit
  `/Dest`), and `outlines` (nested `/Outlines` tree with `/First`, `/Last`,
  `/Next`, `/Prev`, `/Parent`, `/Title`, `/Dest`, `/Count`). Page numbers are
  1-based; an out-of-range annotation page or destination is
  `Error::InvalidPage`.
- Annotations and outlines are options on `WriteOptions` rather than a new
  scene opcode: `Op` is matched exhaustively by other crates (`prelum-svg`),
  so an `Op::Link` would need coordinated scene/SVG changes outside this
  crate. The `WriteOptions` seam is additive and keeps existing `write`
  calls byte-identical to `WriteOptions::default()`.
- Deterministic output: no dates, `/ID` omitted, stable object order, stable
  `Producer` string; two runs are byte-identical, including with
  `compress: true`.
