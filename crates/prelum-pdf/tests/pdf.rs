use std::process::Command;
use std::sync::Arc;

use prelum_pdf::{sp_to_bp, Error, Fonts, Report};
use prelum_scene::{
    CodeSpace, Colour, Font, FontId, MaskShape, Op, Paint, PlacedGlyph, Point, Scene, Segment,
    Shading, SourceSpan, TileShape, Tiling,
};
use prelum_type1::{Library, Path, Segment as OutlineSegment};

const PT: i32 = 65_536;

fn bp(value: f64) -> i32 {
    (value * prelum_pdf::SP_PER_BP).round() as i32
}

fn num(value: f64) -> String {
    let mut text = format!("{value:.6}");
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

fn object_number(value: f64) -> String {
    if value.fract() == 0.0 {
        format!("{}", value as i64)
    } else {
        format!("{}", value as f32)
    }
}

fn font(name: &[u8], size: i32) -> Font {
    Font {
        name: name.to_vec().into_boxed_slice(),
        size,
        shift: 0,
    }
}

fn one_page(ops: Vec<Op>, width: i32, height: i32) -> Scene {
    let mut scene = Scene::default();
    for op in ops {
        scene.push(op);
    }
    scene.push(Op::PageBreak {
        width,
        height,
        span: SourceSpan::SYNTHETIC,
    });
    scene
}

fn multi_page(pages: Vec<(Vec<Op>, i32, i32)>) -> Scene {
    let mut scene = Scene::default();
    for (ops, width, height) in pages {
        for op in ops {
            scene.push(op);
        }
        scene.push(Op::PageBreak {
            width,
            height,
            span: SourceSpan::SYNTHETIC,
        });
    }
    scene
}

struct TestFonts;

impl Fonts for TestFonts {
    fn outline(&self, font: &Font, code: u32) -> Option<Path> {
        if font.name.as_ref() != b"test" {
            return None;
        }
        match code {
            code if code == u32::from(b'A') => Some(Path {
                segments: vec![
                    OutlineSegment::MoveTo(0, 0),
                    OutlineSegment::LineTo(PT, 0),
                    OutlineSegment::LineTo(PT, PT),
                    OutlineSegment::LineTo(0, PT),
                    OutlineSegment::Close,
                ],
                width: PT,
            }),
            code if code == u32::from(b'B') => Some(Path {
                segments: vec![
                    OutlineSegment::MoveTo(0, 0),
                    OutlineSegment::LineTo(PT, PT),
                    OutlineSegment::Close,
                ],
                width: PT,
            }),
            code if code == u32::from(b' ') => Some(Path::default()),
            _ => None,
        }
    }
}

fn write(scene: &Scene) -> (Vec<u8>, Report) {
    write_with(scene, &TestFonts)
}

fn write_with(scene: &Scene, fonts: &dyn Fonts) -> (Vec<u8>, Report) {
    let mut bytes = Vec::new();
    let report = prelum_pdf::write(scene, fonts, &mut bytes).expect("the scene writes");
    validate_pdf(&bytes);
    (bytes, report)
}

fn compact(text: &str) -> String {
    text.chars().filter(|character| !character.is_whitespace()).collect()
}

fn has(text: &str, needle: &str) -> bool {
    compact(text).contains(&compact(needle))
}

fn contains(haystack: &[u8], needle: &[u8]) -> bool {
    !needle.is_empty() && haystack.windows(needle.len()).any(|window| window == needle)
}

fn line_of<'a>(pdf: &'a [u8], marker: &[u8]) -> &'a [u8] {
    let at = pdf
        .windows(marker.len())
        .position(|window| window == marker)
        .expect("the marker is there");
    let start = at + marker.len();
    let end = pdf[start..]
        .iter()
        .position(|&byte| byte == b'\n')
        .map(|offset| start + offset)
        .unwrap_or(pdf.len());
    &pdf[start..end]
}

fn xref_offsets(pdf: &[u8]) -> Vec<usize> {
    let marker = b"startxref\n";
    let xref_at: usize = std::str::from_utf8(line_of(pdf, marker))
        .expect("an ASCII offset")
        .parse()
        .expect("a number");
    assert!(pdf[xref_at..].starts_with(b"xref\n"), "startxref points at xref");
    let after = &pdf[xref_at + 5..];
    let header_end = after
        .iter()
        .position(|&byte| byte == b'\n')
        .expect("an xref header");
    let header = std::str::from_utf8(&after[..header_end]).expect("an ASCII header");
    let mut words = header.split_whitespace();
    assert_eq!(words.next(), Some("0"));
    let count: usize = words.next().expect("a count").parse().expect("a number");
    assert_eq!(words.next(), None);
    let mut entries = &after[header_end + 1..];
    let mut offsets = Vec::new();
    for id in 0..count {
        assert!(entries.len() >= 20, "an xref entry is 20 bytes");
        let entry = &entries[..20];
        assert_eq!(entry[10], b' ');
        assert_eq!(entry[16], b' ');
        assert_eq!(entry[18], b' ');
        assert_eq!(entry[19], b'\n');
        let offset: usize = std::str::from_utf8(&entry[..10])
            .expect("an offset")
            .parse()
            .expect("a number");
        if id == 0 {
            assert_eq!(&entry[..18], b"0000000000 65535 f", "the free entry");
        } else {
            assert_eq!(&entry[11..16], b"00000");
            assert_eq!(entry[17], b'n');
            assert!(
                pdf[offset..].starts_with(format!("{id} 0 obj\n").as_bytes()),
                "object {id} starts at its xref offset"
            );
            if let Some(previous) = offsets.last() {
                assert!(offset > *previous, "xref offsets increase");
            }
            offsets.push(offset);
        }
        entries = &entries[20..];
    }
    assert!(entries.starts_with(b"trailer\n"), "the trailer follows the xref");
    assert!(contains(&pdf[xref_at..], b"/Size "), "the trailer has a size");
    offsets
}

fn validate_pdf(pdf: &[u8]) {
    validate_pdf_version(pdf, b"%PDF-1.7\n");
}

fn validate_pdf_version(pdf: &[u8], header: &[u8]) {
    assert!(pdf.starts_with(header), "the PDF header");
    assert!(pdf.ends_with(b"%%EOF"), "the EOF marker");
    assert!(pdf.len() > 64);
    let offsets = xref_offsets(pdf);
    assert!(!offsets.is_empty(), "at least the catalog and pages");
    let marker = b"startxref\n";
    let xref_at: usize = std::str::from_utf8(line_of(pdf, marker))
        .expect("an ASCII offset")
        .parse()
        .expect("a number");
    let trailer = &pdf[xref_at..];
    assert!(contains(trailer, b"/Root 1 "), "a root reference");
    assert!(contains(trailer, b"/Info "), "an info reference");
    let mut ends = offsets.clone();
    ends.push(xref_at);
    for (index, &offset) in offsets.iter().enumerate() {
        let slice = &pdf[offset..ends[index + 1]];
        let Some(stream_at) = slice
            .windows(7)
            .position(|w| w == b"stream\n")
        else {
            continue;
        };
        let dict = &slice[..stream_at];
        let marker = b"/Length ";
        let at = dict
            .windows(marker.len())
            .position(|w| w == marker)
            .expect("a stream has a length");
        let rest = &dict[at + marker.len()..];
        let end = rest
            .iter()
            .position(|byte| !byte.is_ascii_digit())
            .unwrap_or(rest.len());
        let length: usize = std::str::from_utf8(&rest[..end])
            .expect("an ASCII length")
            .parse()
            .expect("a number");
        let payload = &slice[stream_at + 7..];
        assert!(payload.len() >= length);
        assert_eq!(&payload[length..length + 1], b"\n", "the stream ends with a newline");
        assert!(
            payload[length + 1..].starts_with(b"endstream"),
            "the stream payload has the declared length"
        );
    }
}

fn rule_page() -> Scene {
    one_page(
        vec![Op::Rect {
            x: 0,
            y: PT,
            width: 10 * PT,
            height: PT / 2,
            colour: Colour::Gray(0),
            turn: None,
            opacity: 1.0,
            span: SourceSpan::SYNTHETIC,
        }],
        bp(612.0),
        bp(792.0),
    )
}

fn text_op(matrix: Option<[f64; 6]>) -> Op {
    Op::Text {
        x: 2 * PT,
        y: 3 * PT,
        font: FontId(0),
        width: 2 * PT,
        glyphs: vec![
            PlacedGlyph {
                code: u32::from(b'A'),
                advance: PT,
                x_offset: PT / 2,
                y_offset: PT / 4,
            },
            PlacedGlyph {
                code: u32::from(b' '),
                advance: PT,
                ..PlacedGlyph::default()
            },
        ],
        text: None,
        matrix: matrix.map(Box::new),
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    }
}

fn full_path(paint: Paint) -> Op {
    Op::Path {
        start: Point { x: 0, y: 0 },
        segments: vec![
            Segment::Line(Point { x: 10 * PT, y: 0 }),
            Segment::Line(Point {
                x: 10 * PT,
                y: 5 * PT,
            }),
            Segment::Close,
        ],
        paint,
        colour: Colour::Rgb(255, 0, 0),
        width: PT / 2,
        dash: vec![2 * PT, PT],
        join: 1,
        cap: 2,
        miter: 4.0,
        opacity: 0.5,
        shading: None,
        tiling: None,
        blend: Some("Screen".to_string()),
        mask: None,
        span: SourceSpan::SYNTHETIC,
    }
}

#[test]
fn a_rule_produces_a_valid_pdf() {
    let scene = rule_page();
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.pages, 1);
    assert!(report.objects > 4);
    assert!(has(&text, "/Type /Catalog"));
    assert!(has(&text, "/Type /Pages"));
    assert!(has(&text, "/Count 1"));
    assert!(has(&text, "/Type /Page /Parent"));
    assert!(has(&text, "/MediaBox [0 0 612 792]"));
    assert!(has(&text, "/Info"));
    assert!(has(&text, "(Prelum 0.0.1)"));
    assert!(!text.contains("/CreationDate"));
    assert!(!text.contains("/ModDate"));
    assert!(!text.contains("1 0 0 -1 0 "));
    assert!(text.contains(&format!(
        "0 {} 9.96264 0.498132 re",
        num(sp_to_bp(bp(792.0)) - sp_to_bp(PT) - sp_to_bp(PT / 2))
    )));
    assert!(text.contains("\nf\n"));
    assert!(text.contains("/Length "));
}

#[test]
fn double_runs_are_byte_identical() {
    let mut scene = Scene::default();
    scene.add_font(font(b"test", 10 * PT));
    for op in [
        Op::Rect {
            x: 0,
            y: PT,
            width: 10 * PT,
            height: PT / 2,
            colour: Colour::Gray(0),
            turn: None,
            opacity: 1.0,
            span: SourceSpan::SYNTHETIC,
        },
        full_path(Paint::Eofill),
        text_op(None),
        Op::Clip {
            start: Point { x: 0, y: 0 },
            segments: vec![
                Segment::Line(Point { x: PT, y: 0 }),
                Segment::Line(Point { x: PT, y: PT }),
                Segment::Close,
            ],
            even_odd: true,
            span: SourceSpan::SYNTHETIC,
        },
        Op::Unclip {
            span: SourceSpan::SYNTHETIC,
        },
    ] {
        scene.push(op);
    }
    scene.push(Op::PageBreak {
        width: 612 * PT,
        height: 792 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let (first, report) = write(&scene);
    let (second, report_again) = write(&scene);
    assert_eq!(first, second);
    assert_eq!(report, report_again);
    assert_eq!(report.glyphs, 2);
}
#[test]
fn a_multi_page_scene_writes_a_page_tree() {
    let scene = multi_page(vec![
        (
            vec![Op::Rect {
                x: 0,
                y: 0,
                width: PT,
                height: PT,
                colour: Colour::Gray(0),
                turn: None,
                opacity: 1.0,
                span: SourceSpan::SYNTHETIC,
            }],
            bp(100.0),
            bp(50.0),
        ),
        (
            vec![Op::Rect {
                x: 0,
                y: 0,
                width: PT,
                height: PT,
                colour: Colour::Gray(0),
                turn: None,
                opacity: 1.0,
                span: SourceSpan::SYNTHETIC,
            }],
            bp(200.0),
            bp(300.0),
        ),
    ]);
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.pages, 2);
    assert!(has(&text, "/Count 2"));
    assert!(has(
        &text,
        &format!(
            "/MediaBox [0 0 {} {}]",
            num(sp_to_bp(bp(100.0))),
            num(sp_to_bp(bp(50.0)))
        )
    ));
    assert!(has(
        &text,
        &format!(
            "/MediaBox [0 0 {} {}]",
            num(sp_to_bp(bp(200.0))),
            num(sp_to_bp(bp(300.0)))
        )
    ));
    assert!(!text.contains("1 0 0 -1 0 "));
    assert!(text.contains(&format!(
        "0 {} 0.996264 0.996264 re",
        num(sp_to_bp(bp(50.0)) - sp_to_bp(PT))
    )));
    assert!(text.contains(&format!(
        "0 {} 0.996264 0.996264 re",
        num(sp_to_bp(bp(300.0)) - sp_to_bp(PT))
    )));
    assert_eq!(compact(&text).matches("/Type/Page").count(), 3);
}

#[test]
fn paths_keep_paint_geometry_and_graphics_state() {
    let scene = one_page(vec![full_path(Paint::Stroke)], 20 * PT, 20 * PT);
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.contains("1 0 0 RG"));
    assert!(text.contains("0.498132 w"));
    assert!(text.contains("2 J"));
    assert!(text.contains("1 j"));
    assert!(text.contains("4 M"));
    assert!(text.contains("[1.992528 0.996264] 0 d"));
    assert!(text.contains("/GS1 gs"));
    assert!(has(&text, "/ca 0.5"));
    assert!(has(&text, "/CA 0.5"));
    assert!(has(&text, "/BM /Screen"));
    assert!(text.contains(&format!(
        "9.96264 {} l\nh\nS",
        num(sp_to_bp(20 * PT) - sp_to_bp(5 * PT))
    )));
    assert_eq!(report.shadings, 0);

    let scene = one_page(vec![full_path(Paint::Eofill)], 20 * PT, 20 * PT);
    let (pdf, _) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.contains("1 0 0 rg"));
    assert!(text.contains("f*"));
    assert!(!text.contains(" RG\n"));

    let turned = one_page(
        vec![Op::Rect {
            x: 0,
            y: 0,
            width: PT,
            height: PT,
            colour: Colour::Gray(0),
            turn: Some(Box::new([0.0, 1.0, -1.0, 0.0, 2.0, 3.0])),
            opacity: 1.0,
            span: SourceSpan::SYNTHETIC,
        }],
        10 * PT,
        10 * PT,
    );
    let (pdf, _) = write(&turned);
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.contains("0 -1 1 0 -7.96264 6.96264 cm"));
}

#[test]
fn a_colour_uses_the_shortest_decimal_that_round_trips_its_byte() {
    let mut path = full_path(Paint::Fill);
    if let Op::Path { colour, .. } = &mut path {
        *colour = Colour::Rgb(173, 173, 224);
    }
    let (pdf, _) = write(&one_page(vec![path], 20 * PT, 20 * PT));
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.contains("0.68 0.68 0.88 rg"), "{text}");
}

#[test]
fn clips_wrap_their_contents_and_stay_balanced() {
    let scene = one_page(
        vec![
            Op::Clip {
                start: Point { x: 0, y: 0 },
                segments: vec![
                    Segment::Line(Point { x: 4 * PT, y: 0 }),
                    Segment::Line(Point { x: 4 * PT, y: 4 * PT }),
                    Segment::Close,
                ],
                even_odd: true,
                span: SourceSpan::SYNTHETIC,
            },
            Op::Rect {
                x: 0,
                y: 0,
                width: PT,
                height: PT,
                colour: Colour::Gray(0),
                turn: None,
                opacity: 1.0,
                span: SourceSpan::SYNTHETIC,
            },
            Op::Unclip {
                span: SourceSpan::SYNTHETIC,
            },
        ],
        10 * PT,
        10 * PT,
    );
    let (pdf, _) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.contains("W* n"));
    assert!(text.contains("q\n0 9.96264 m\n3.985056 9.96264 l\n3.985056 5.977584 l\nh\nW* n\n"));
    assert_eq!(
        text.lines().filter(|line| *line == "q").count(),
        text.lines().filter(|line| *line == "Q").count()
    );
}

#[test]
fn a_group_is_a_form_xobject_with_opacity() {
    let scene = one_page(
        vec![
            Op::Group {
                opacity: 0.5,
                matrix: [1.0, 0.0, 0.0, 1.0, 2.0, 3.0],
                span: SourceSpan::SYNTHETIC,
            },
            full_path(Paint::Fill),
            Op::EndGroup {
                span: SourceSpan::SYNTHETIC,
            },
        ],
        20 * PT,
        20 * PT,
    );
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.groups, 1);
    assert!(has(&text, "/Subtype /Form"));
    assert!(has(&text, "/FormType 1"));
    assert!(has(&text, "/S /Transparency"));
    assert!(has(&text, "/CS /DeviceRGB"));
    assert!(has(&text, "/I true"));
    assert!(has(&text, "/BBox ["));
    assert!(text.contains("1 0 0 1 2 -3 cm"));
    assert!(text.contains(" Do"));
    assert!(text.contains("/GS1 gs"));
    assert!(has(&text, "/ca 0.5"));
    assert!(!text.contains("/SMask"));
}

#[test]
fn a_mask_is_a_soft_mask_form() {
    let mask = Op::Mask {
        id: 7,
        shapes: vec![MaskShape {
            start: Point { x: 0, y: 0 },
            segments: vec![
                Segment::Line(Point { x: 10 * PT, y: 0 }),
                Segment::Line(Point { x: 10 * PT, y: 10 * PT }),
                Segment::Close,
            ],
            paint: Paint::Fill,
            colour: Colour::Gray(255),
            width: 0,
            join: 0,
            miter: 10.0,
            shading: None,
        }],
        ops: Vec::new(),
        matrix: [1.0, 0.0, 0.0, 1.0, 5.0, 6.0],
        span: SourceSpan::SYNTHETIC,
    };
    let mut painted = full_path(Paint::Fill);
    if let Op::Path { mask, .. } = &mut painted {
        *mask = Some(7);
    }
    let scene = one_page(vec![mask, painted], 20 * PT, 20 * PT);
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.masks, 1);
    assert!(has(&text, "/Type /Mask"));
    assert!(has(&text, "/S /Luminosity"));
    assert!(has(&text, "/G "));
    assert!(has(&text, "/BC [0 0 0]"));
    assert!(has(&text, "/Matrix [1 0 0 1 5 -6]"));
    assert!(has(&text, "/Group"));
    assert!(text.contains("/GS1 gs"));
    assert!(has(&text, "/SMask <<"));
}

#[test]
fn an_unknown_mask_is_an_error() {
    let mut op = full_path(Paint::Fill);
    if let Op::Path { mask, .. } = &mut op {
        *mask = Some(99);
    }
    let scene = one_page(vec![op], 10 * PT, 10 * PT);
    let mut bytes = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut bytes),
        Err(Error::UnknownMask { id: 99 })
    );
}

#[test]
fn jpeg_bytes_are_embedded_with_dct_decode() {
    let data = include_bytes!("fixtures/rgb.jpg");
    let scene = one_page(
        vec![Op::Image {
            origin: Point { x: 0, y: 0 },
            u: Point { x: 2 * PT, y: 0 },
            v: Point { x: 0, y: 2 * PT },
            data: Arc::from(data.to_vec()),
            mime: "image/jpeg",
            interpolate: true,
            span: SourceSpan::SYNTHETIC,
        }],
        10 * PT,
        10 * PT,
    );
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.images, 1);
    assert!(has(&text, "/Subtype /Image"));
    assert!(has(&text, "/Filter /DCTDecode"));
    assert!(has(&text, "/Width 2"));
    assert!(has(&text, "/Height 2"));
    assert!(has(&text, "/ColorSpace /DeviceRGB"));
    assert!(has(&text, "/BitsPerComponent 8"));
    assert!(has(&text, "/Interpolate true"));
    assert!(pdf.windows(data.len()).any(|window| window == data));
    assert!(text.contains("/X1 Do"));
}

#[test]
fn png_bytes_are_decoded_and_alpha_becomes_an_smask() {
    let rgb = include_bytes!("fixtures/rgb.png");
    let scene = one_page(
        vec![Op::Image {
            origin: Point { x: 0, y: 0 },
            u: Point { x: 2 * PT, y: 0 },
            v: Point { x: 0, y: 2 * PT },
            data: Arc::from(rgb.to_vec()),
            mime: "image/png",
            interpolate: false,
            span: SourceSpan::SYNTHETIC,
        }],
        10 * PT,
        10 * PT,
    );
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.images, 1);
    assert!(has(&text, "/ColorSpace /DeviceRGB"));
    assert!(!has(&text, "/Filter /DCTDecode"));
    assert!(!text.contains("/SMask"));
    let pixels = [255u8, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0];
    assert!(pdf.windows(pixels.len()).any(|window| window == pixels));

    let rgba = include_bytes!("fixtures/rgba.png");
    let scene = one_page(
        vec![Op::Image {
            origin: Point { x: 0, y: 0 },
            u: Point { x: 2 * PT, y: 0 },
            v: Point { x: 0, y: 2 * PT },
            data: Arc::from(rgba.to_vec()),
            mime: "image/png",
            interpolate: false,
            span: SourceSpan::SYNTHETIC,
        }],
        10 * PT,
        10 * PT,
    );
    let (pdf, _) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/SMask "));
    let alpha = [255u8, 128, 0, 64];
    assert!(pdf.windows(alpha.len()).any(|window| window == alpha));
    assert!(has(&text, "/ColorSpace /DeviceGray"));
}

#[test]
fn unsupported_or_invalid_images_are_errors() {
    let scene = one_page(
        vec![Op::Image {
            origin: Point { x: 0, y: 0 },
            u: Point { x: PT, y: 0 },
            v: Point { x: 0, y: PT },
            data: Arc::from(b"GIF89a".to_vec()),
            mime: "image/gif",
            interpolate: false,
            span: SourceSpan::SYNTHETIC,
        }],
        PT,
        PT,
    );
    let mut bytes = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut bytes),
        Err(Error::UnsupportedImage { mime: "image/gif" })
    );
    let scene = one_page(
        vec![Op::Image {
            origin: Point { x: 0, y: 0 },
            u: Point { x: PT, y: 0 },
            v: Point { x: 0, y: PT },
            data: Arc::from(b"\xFF\xD8\xFF".to_vec()),
            mime: "image/jpeg",
            interpolate: false,
            span: SourceSpan::SYNTHETIC,
        }],
        PT,
        PT,
    );
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut bytes),
        Err(Error::InvalidImage)
    );
}

fn pdf_inclusion_source() -> Vec<u8> {
    let mut scene = Scene::default();
    scene.add_font(font(b"testfont", 10 * PT));
    scene.push(Op::Rect {
        x: 0,
        y: 0,
        width: 20 * PT,
        height: PT,
        colour: Colour::Gray(0),
        turn: None,
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(full_path(Paint::Fill));
    scene.push(shaded_path(Shading::Linear {
        from: Point { x: 0, y: 0 },
        to: Point { x: 20 * PT, y: 0 },
        stops: vec![(0.0, Colour::Gray(0)), (1.0, Colour::Gray(255))],
    }));
    let png = include_bytes!("fixtures/rgb.png");
    scene.push(Op::Image {
        origin: Point { x: PT, y: PT },
        u: Point { x: 2 * PT, y: 0 },
        v: Point { x: 0, y: 2 * PT },
        data: Arc::from(png.to_vec()),
        mime: "image/png",
        interpolate: false,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::Text {
        x: 2 * PT,
        y: 10 * PT,
        font: FontId(0),
        width: 11 * PT,
        glyphs: vec![placed(b'A', 5 * PT), placed(b'B', 6 * PT)],
        text: None,
        matrix: None,
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::PageBreak {
        width: bp(50.0),
        height: bp(50.0),
        span: SourceSpan::SYNTHETIC,
    });
    let options = prelum_pdf::WriteOptions {
        compress: true,
        ..Default::default()
    };
    let mut pdf = Vec::new();
    let report = prelum_pdf::write_with(&scene, &synthetic_library(), &options, &mut pdf)
        .expect("the compressed source writes");
    validate_pdf(&pdf);
    assert_eq!(report.images, 1);
    pdf
}

fn multi_page_text_source() -> Vec<u8> {
    let mut scene = Scene::default();
    scene.add_font(font(b"testfont", 10 * PT));
    for (letter, advance, width, height) in [
        (b'A', 5 * PT, bp(50.0), bp(50.0)),
        (b'B', 6 * PT, bp(100.0), bp(100.0)),
    ] {
        scene.push(Op::Text {
            x: 2 * PT,
            y: 10 * PT,
            font: FontId(0),
            width: advance,
            glyphs: vec![placed(letter, advance)],
            text: None,
            matrix: None,
            colour: Colour::Gray(0),
            opacity: 1.0,
            span: SourceSpan::SYNTHETIC,
        });
        scene.push(Op::PageBreak {
            width,
            height,
            span: SourceSpan::SYNTHETIC,
        });
    }
    let (pdf, report) = write_with(&scene, &synthetic_library());
    assert_eq!(report.pages, 2);
    pdf
}

fn pdf_image_scene(data: Vec<u8>, mime: &'static str) -> Scene {
    one_page(
        vec![Op::Image {
            origin: Point { x: 2 * PT, y: 2 * PT },
            u: Point { x: 20 * PT, y: 0 },
            v: Point { x: 0, y: 20 * PT },
            data: Arc::from(data),
            mime,
            interpolate: false,
            span: SourceSpan::SYNTHETIC,
        }],
        bp(100.0),
        bp(100.0),
    )
}

fn tiny_pdf(objects: &[&str], encrypt: bool) -> Vec<u8> {
    let mut out = b"%PDF-1.4\n".to_vec();
    let mut offsets = Vec::new();
    for (index, object) in objects.iter().enumerate() {
        offsets.push(out.len());
        out.extend_from_slice(format!("{} 0 obj\n{}\nendobj\n", index + 1, object).as_bytes());
    }
    let xref = out.len();
    out.extend_from_slice(format!("xref\n0 {}\n", objects.len() + 1).as_bytes());
    out.extend_from_slice(b"0000000000 65535 f \n");
    for offset in offsets {
        out.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
    }
    let extra = if encrypt {
        " /Encrypt 4 0 R /ID [<000102030405060708090A0B0C0D0E0F> <000102030405060708090A0B0C0D0E0F>]"
    } else {
        ""
    };
    out.extend_from_slice(
        format!(
            "trailer\n<< /Size {} /Root 1 0 R{} >>\nstartxref\n{}\n%%EOF\n",
            objects.len() + 1,
            extra,
            xref
        )
        .as_bytes(),
    );
    out
}

fn encrypted_source_pdf() -> Vec<u8> {
    const HEX64: &str = "000102030405060708090A0B0C0D0E0F101112131415161718191A1B1C1D1E1F";
    let encrypt = format!(
        "<< /Filter /Standard /V 1 /R 2 /O <{HEX64}> /U <{HEX64}> /P -4 >>"
    );
    tiny_pdf(
        &[
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 10 10] >>",
            &encrypt,
        ],
        true,
    )
}

#[test]
fn pdf_pages_are_included_as_form_xobjects_with_resources() {
    let source = pdf_inclusion_source();
    let scene = pdf_image_scene(source.clone(), "application/pdf");
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.images, 1);
    assert!(has(&text, "/Subtype /Form"));
    assert!(has(&text, "/FormType 1"));
    assert!(has(&text, "/BBox [0 0 50 50]"));
    assert!(has(&text, "/Matrix"));
    assert!(has(&text, "/Resources"));
    assert!(has(&text, "/XObject"));
    assert!(has(&text, "/Subtype /Image"));
    assert!(has(&text, "/Font"));
    assert!(has(&text, "/Shading"));
    assert!(has(&text, "/ExtGState"));
    assert!(has(&text, "/X1 Do"));

    let (again, report_again) = write(&scene);
    assert_eq!(pdf, again, "PDF inclusion is deterministic");
    assert_eq!(report, report_again);

    let fallback = pdf_image_scene(source, "application/octet-stream");
    let (fallback_pdf, fallback_report) = write(&fallback);
    assert_eq!(fallback_report.images, 1);
    assert!(has(
        &String::from_utf8_lossy(&fallback_pdf),
        "/Subtype /Form"
    ));

    let options = prelum_pdf::WriteOptions {
        compress: true,
        ..Default::default()
    };
    let mut compressed = Vec::new();
    let compressed_report =
        prelum_pdf::write_with(&scene, &TestFonts, &options, &mut compressed)
            .expect("the compressed destination writes");
    validate_pdf(&compressed);
    assert_eq!(compressed_report.images, 1);
    let mut compressed_again = Vec::new();
    prelum_pdf::write_with(&scene, &TestFonts, &options, &mut compressed_again)
        .expect("the compressed destination writes again");
    assert_eq!(compressed, compressed_again, "compressed inclusion is deterministic");
    qpdf_check(&compressed, "pdf-inclusion-compressed");

    qpdf_check(&pdf, "pdf-inclusion");
    let path = pdf_path("pdf-inclusion");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "AB", "pdftotext reads the included PDF text");
    }
    let prefix = std::env::temp_dir().join(format!("prelum-pdf-{}-pdf-render", std::process::id()));
    if let Some(output) = run_tool(
        "pdftoppm",
        &[
            "-png",
            "-r",
            "72",
            "-singlefile",
            path.to_str().unwrap(),
            prefix.to_str().unwrap(),
        ],
    ) {
        assert!(
            output.status.success(),
            "pdftoppm failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let png = prefix.with_extension("png");
        let rendered = std::fs::read(&png).expect("poppler rendered an image");
        assert!(rendered.len() > 50);
        let _ = std::fs::remove_file(&png);
    }
    let _ = std::fs::remove_file(&path);
}

#[test]
fn pdf_inclusion_selects_the_first_page_of_a_multi_page_source() {
    let source = multi_page_text_source();
    let scene = pdf_image_scene(source, "application/pdf");
    let (pdf, report) = write(&scene);
    assert_eq!(report.images, 1);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/BBox [0 0 50 50]"));
    assert!(!has(&text, "/BBox [0 0 100 100]"));

    let path = pdf_path("pdf-first-page");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "A", "only page 1 is included");
    }
    let _ = std::fs::remove_file(&path);
}

#[test]
fn malformed_and_encrypted_pdfs_are_errors() {
    let malformed = b"%PDF-1.7\nthis is not a valid document\n".to_vec();
    let scene = pdf_image_scene(malformed, "application/pdf");
    let mut out = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut out),
        Err(Error::InvalidImage)
    );

    let scene = pdf_image_scene(Vec::new(), "application/pdf");
    let mut out = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut out),
        Err(Error::InvalidImage)
    );

    let scene = pdf_image_scene(encrypted_source_pdf(), "application/pdf");
    let mut out = Vec::new();
    assert!(matches!(
        prelum_pdf::write(&scene, &TestFonts, &mut out),
        Err(Error::UnsupportedImage {
            mime: "application/pdf"
        }) | Err(Error::InvalidImage)
    ));

    let no_pages = tiny_pdf(
        &[
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [] /Count 0 >>",
        ],
        false,
    );
    let scene = pdf_image_scene(no_pages, "application/pdf");
    let mut out = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut out),
        Err(Error::InvalidImage)
    );
}

fn shaded_path(shading: Shading) -> Op {
    let mut op = full_path(Paint::Fill);
    if let Op::Path {
        shading: slot,
        opacity,
        blend,
        dash,
        ..
    } = &mut op
    {
        *slot = Some(Box::new(shading));
        *opacity = 1.0;
        *blend = None;
        dash.clear();
    }
    op
}

#[test]
fn linear_and_radial_shadings_are_written() {
    let linear = Shading::Linear {
        from: Point { x: 0, y: 0 },
        to: Point { x: 10 * PT, y: 0 },
        stops: vec![
            (0.0, Colour::Rgb(255, 0, 0)),
            (1.0, Colour::Rgb(0, 0, 255)),
        ],
    };
    let scene = one_page(vec![shaded_path(linear)], 20 * PT, 20 * PT);
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.shadings, 1);
    assert!(has(&text, "/ShadingType 2"));
    assert!(has(&text, "/ColorSpace /DeviceRGB"));
    assert!(has(&text, "/Coords [0 19.92528 9.96264 19.92528]"));
    assert!(has(&text, "/FunctionType 2"));
    assert!(has(&text, "/Extend [true true]"));
    assert!(text.contains("/Sh1 sh"));
    assert!(text.contains("W n"));

    let radial = Shading::Radial {
        from: Point { x: 0, y: 0 },
        from_radius: 0,
        to: Point { x: 5 * PT, y: 5 * PT },
        to_radius: 5 * PT,
        affine: Some(Box::new([2.0, 0.0, 0.0, 2.0, 0.0, 0.0])),
        stops: vec![
            (0.0, Colour::Gray(0)),
            (0.5, Colour::Gray(128)),
            (1.0, Colour::Gray(255)),
        ],
    };
    let scene = one_page(vec![shaded_path(radial)], 20 * PT, 20 * PT);
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.shadings, 1);
    assert!(has(&text, "/ShadingType 3"));
    assert!(has(
        &text,
        "/Coords [0 19.92528 0 4.98132 14.94396 4.98132]"
    ));
    assert!(has(&text, "/Extend [true false]"));
    assert!(has(&text, "/FunctionType 3"));
    assert!(has(&text, "/Bounds [0.5]"));
    assert!(text.contains("2 0 0 2 0 -19.92528 cm"));
    assert!(text.contains("/Sh1 sh"));
}

#[test]
fn a_shading_without_stops_is_an_error() {
    let shading = Shading::Linear {
        from: Point { x: 0, y: 0 },
        to: Point { x: PT, y: 0 },
        stops: Vec::new(),
    };
    let scene = one_page(vec![shaded_path(shading)], PT, PT);
    let mut bytes = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut bytes),
        Err(Error::InvalidShading)
    );
}

#[test]
fn a_tiling_pattern_is_embedded_as_a_coloured_pattern() {
    let tiling = Tiling {
        bbox: [Point { x: 0, y: 0 }, Point { x: PT, y: PT }],
        matrix: [1.0, 0.0, 0.0, 1.0, 0.0, 0.0],
        xstep: PT,
        ystep: PT,
        pdf_space: false,
        tile: vec![TileShape {
            start: Point { x: 0, y: 0 },
            segments: vec![
                Segment::Line(Point { x: PT, y: 0 }),
                Segment::Line(Point { x: PT, y: PT }),
            ],
            paint: Paint::Stroke,
            colour: Colour::Gray(0),
            width: PT / 10,
            join: 0,
            miter: 10.0,
            opacity: 1.0,
        }],
    };
    let mut op = full_path(Paint::Fill);
    if let Op::Path {
        tiling: slot,
        opacity,
        blend,
        dash,
        ..
    } = &mut op
    {
        *slot = Some(Box::new(tiling));
        *opacity = 1.0;
        *blend = None;
        dash.clear();
    }
    let scene = one_page(vec![op], 20 * PT, 20 * PT);
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.tilings, 1);
    assert!(has(&text, "/PatternType 1"));
    assert!(has(&text, "/PaintType 1"));
    assert!(has(&text, "/TilingType 1"));
    assert!(has(&text, "/BBox [0 18.929016 0.996264 19.92528]"));
    assert!(has(&text, "/XStep 0.996264"));
    assert!(has(&text, "/YStep 0.996264"));
    assert!(has(&text, "/Matrix [1 0 0 1 0 0]"));
    assert!(text.contains("/Pattern cs"));
    assert!(text.contains("/P1 scn"));
    assert!(text.contains(&format!("{} w", num(sp_to_bp(PT / 10)))));
}

#[test]
fn text_is_drawn_as_glyph_outlines() {
    let mut scene = Scene::default();
    scene.add_font(font(b"test", 10 * PT));
    scene.push(text_op(None));
    scene.push(Op::PageBreak {
        width: 20 * PT,
        height: 20 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let (pdf, report) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert_eq!(report.glyphs, 2);
    assert!(text.contains("0 g\n"));
    let pen_x = sp_to_bp(2 * PT + PT / 2);
    let baseline = sp_to_bp(3 * PT - PT / 4);
    let page_top = sp_to_bp(20 * PT);
    assert!(text.contains(&format!("{} {} m", num(pen_x), num(page_top - baseline))));
    assert!(text.contains(&format!(
        "{} {} l",
        num(pen_x + sp_to_bp(PT)),
        num(page_top - baseline)
    )));
    assert!(text.contains("f\n"));
    assert!(!text.contains("/Subtype /Type1"));

    let mut scene = Scene::default();
    scene.add_font(font(b"test", 10 * PT));
    scene.push(text_op(Some([1.0, 0.0, 0.0, 1.0, 1.0, 2.0])));
    scene.push(Op::PageBreak {
        width: 20 * PT,
        height: 20 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let (pdf, _) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.contains("1 0 0 1 1 -2 cm"));
    assert!(text.contains("f\n"));
}

#[test]
fn missing_glyph_outlines_are_errors() {
    let mut scene = Scene::default();
    scene.add_font(font(b"test", 10 * PT));
    let mut op = text_op(None);
    if let Op::Text { glyphs, .. } = &mut op {
        glyphs[0].code = u32::from(b'Z');
    }
    scene.push(op);
    scene.push(Op::PageBreak {
        width: 20 * PT,
        height: 20 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let mut bytes = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut bytes),
        Err(Error::NoOutline {
            font: FontId(0),
            code: u32::from(b'Z')
        })
    );
}

#[test]
fn an_unterminated_scene_is_an_error() {
    let mut scene = Scene::default();
    scene.push(Op::Rect {
        x: 0,
        y: 0,
        width: PT,
        height: PT,
        colour: Colour::Gray(0),
        turn: None,
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    let mut bytes = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut bytes),
        Err(Error::UnterminatedPage)
    );
}

#[test]
fn pages_use_big_point_coordinates_without_a_page_flip() {
    assert_eq!(sp_to_bp(PT), 0.996264);
    assert_eq!(sp_to_bp(72 * PT), 71.731009);
    let scene = one_page(Vec::new(), bp(612.0), bp(792.0));
    let (pdf, _) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/MediaBox [0 0 612 792]"));
    assert!(!text.contains("1 0 0 -1 0 "), "the page has no global flip");
}

#[test]
fn qpdf_accepts_the_document_when_installed() {
    let mut scene = Scene::default();
    scene.add_font(font(b"test", 10 * PT));
    for op in [
        full_path(Paint::Stroke),
        text_op(None),
        Op::Group {
            opacity: 0.5,
            matrix: [1.0, 0.0, 0.0, 1.0, 0.0, 0.0],
            span: SourceSpan::SYNTHETIC,
        },
        full_path(Paint::Fill),
        Op::EndGroup {
            span: SourceSpan::SYNTHETIC,
        },
    ] {
        scene.push(op);
    }
    scene.push(Op::PageBreak {
        width: 612 * PT,
        height: 792 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let (pdf, _) = write(&scene);
    let path = std::env::temp_dir().join(format!("prelum-pdf-check-{}.pdf", std::process::id()));
    std::fs::write(&path, &pdf).expect("the PDF is written");
    match Command::new("qpdf").arg("--check").arg(&path).output() {
        Ok(output) => {
            let _ = std::fs::remove_file(&path);
            assert!(
                output.status.success(),
                "qpdf --check failed: {}",
                String::from_utf8_lossy(&output.stderr)
            );
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            let _ = std::fs::remove_file(&path);
        }
        Err(error) => panic!("qpdf could not run: {error}"),
    }
}

fn encrypt(plain: &[u8], key: u16) -> Vec<u8> {
    let mut register = key;
    plain
        .iter()
        .map(|&byte| {
            let cipher = byte ^ (register >> 8) as u8;
            register = u16::from(cipher)
                .wrapping_add(register)
                .wrapping_mul(52_845)
                .wrapping_add(22_719);
            cipher
        })
        .collect()
}

fn pfb_segment(out: &mut Vec<u8>, kind: u8, body: &[u8]) {
    out.push(0x80);
    out.push(kind);
    out.extend_from_slice(&u32::try_from(body.len()).unwrap().to_le_bytes());
    out.extend_from_slice(body);
}

fn charstring_blob(program: &[u8]) -> Vec<u8> {
    let mut plain = vec![0, 0, 0, 0];
    plain.extend_from_slice(program);
    encrypt(&plain, 4_330)
}

fn cs_num(out: &mut Vec<u8>, value: i32) {
    out.push(255);
    out.extend_from_slice(&value.to_be_bytes());
}

fn cs_op(out: &mut Vec<u8>, operator: u8) {
    out.push(operator);
}

fn glyph_square(width: i32, height: i32) -> Vec<u8> {
    let mut cs = Vec::new();
    cs_num(&mut cs, 0);
    cs_num(&mut cs, width);
    cs_op(&mut cs, 13);
    cs_num(&mut cs, 0);
    cs_num(&mut cs, 0);
    cs_op(&mut cs, 21);
    cs_num(&mut cs, width);
    cs_num(&mut cs, 0);
    cs_op(&mut cs, 5);
    cs_num(&mut cs, 0);
    cs_num(&mut cs, height);
    cs_op(&mut cs, 5);
    cs_num(&mut cs, -width);
    cs_num(&mut cs, 0);
    cs_op(&mut cs, 5);
    cs_num(&mut cs, 0);
    cs_num(&mut cs, -height);
    cs_op(&mut cs, 5);
    cs_op(&mut cs, 9);
    cs_op(&mut cs, 14);
    cs
}

fn glyph_space(width: i32) -> Vec<u8> {
    let mut cs = Vec::new();
    cs_num(&mut cs, 0);
    cs_num(&mut cs, width);
    cs_op(&mut cs, 13);
    cs_op(&mut cs, 14);
    cs
}

fn test_font_program() -> Vec<u8> {
    let clear = concat!(
        "%!PS-AdobeFont-1.0: TestFont 1.0\n",
        "/FontName /TestFont def\n",
        "/FontInfo 3 dict dup begin\n",
        "/FullName (Test Font) readonly def\n",
        "/ItalicAngle 0 def\n",
        "end readonly def\n",
        "/FontMatrix [0.001 0 0 0.001 0 0] readonly def\n",
        "/FontBBox {0 0 600 700} readonly def\n",
        "/Encoding 256 array\n",
        "0 1 255 {1 index exch /.notdef put} for\n",
        "dup 32 /space put\n",
        "dup 65 /A put\n",
        "dup 66 /B put\n",
        "readonly def\n",
        "currentfile eexec\n",
    );
    let glyphs: [(&[u8], Vec<u8>); 3] = [
        (b"A", glyph_square(500, 700)),
        (b"B", glyph_square(600, 600)),
        (b"space", glyph_space(250)),
    ];
    let mut plain = Vec::new();
    plain.extend_from_slice(b"dup/Private 8 dict dup begin\n");
    plain.extend_from_slice(b"/RD{string currentfile exch readstring pop}def\n");
    plain.extend_from_slice(b"/Subrs 0 array\n");
    plain.extend_from_slice(b"/CharStrings 3 dict dup begin\n");
    for (name, charstring) in glyphs {
        let blob = charstring_blob(&charstring);
        plain.push(b'/');
        plain.extend_from_slice(name);
        plain.extend_from_slice(format!(" {} RD ", blob.len()).as_bytes());
        plain.extend_from_slice(&blob);
        plain.extend_from_slice(b" ND\n");
    }
    plain.extend_from_slice(b"end end\n");
    let mut encrypted = vec![0u8; 4];
    encrypted.extend_from_slice(&plain);
    let encrypted = encrypt(&encrypted, 55_665);
    let mut out = Vec::new();
    pfb_segment(&mut out, 1, clear.as_bytes());
    pfb_segment(&mut out, 2, &encrypted);
    pfb_segment(&mut out, 3, b"");
    out
}

fn synthetic_library() -> Library {
    let mut library = Library::new();
    library
        .insert(b"testfont", &test_font_program())
        .expect("the synthetic font parses");
    library
}

/// A font provider whose TFM metrics answer for codes the scene did not draw.
struct MetricFonts {
    library: Library,
    widths: Vec<(u32, f64)>,
}

impl Fonts for MetricFonts {
    fn outline(&self, font: &Font, code: u32) -> Option<Path> {
        <Library as Fonts>::outline(&self.library, font, code)
    }

    fn type1_program(&self, font: &Font) -> Option<prelum_pdf::Type1Program<'_>> {
        <Library as Fonts>::type1_program(&self.library, font)
    }

    fn type1_width(&self, _font: &Font, code: u32) -> Option<f64> {
        self.widths
            .iter()
            .find_map(|&(known, width)| (known == code).then_some(width))
    }
}

fn embedded_text_scene(glyphs: Vec<PlacedGlyph>) -> Scene {
    let mut scene = Scene::default();
    scene.add_font(font(b"testfont", 10 * PT));
    let width = glyphs
        .iter()
        .fold(0i32, |sum, glyph| sum.saturating_add(glyph.advance));
    scene.push(Op::Text {
        x: 2 * PT,
        y: 3 * PT,
        font: FontId(0),
        width,
        glyphs,
        text: None,
        matrix: None,
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::PageBreak {
        width: 20 * PT,
        height: 20 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    scene
}

fn placed(code: u8, advance: i32) -> PlacedGlyph {
    PlacedGlyph {
        code: u32::from(code),
        advance,
        ..PlacedGlyph::default()
    }
}

fn array_after<'a>(pdf: &'a str, key: &str) -> &'a str {
    let at = pdf.find(key).expect("the key is there");
    let rest = pdf[at + key.len()..].trim_start();
    let rest = rest.strip_prefix('[').expect("an array follows");
    let end = rest.find(']').expect("the array closes");
    &rest[..end]
}

fn widths_of(pdf: &str) -> Vec<f64> {
    array_after(pdf, "/Widths")
        .split_whitespace()
        .map(|word| word.parse().expect("a width number"))
        .collect()
}

fn number_after(text: &str, key: &str) -> f64 {
    let at = text.find(key).expect("the key is there") + key.len();
    let rest = text[at..].trim_start();
    let end = rest
        .find(|character: char| !(character.is_ascii_digit() || character == '.' || character == '-'))
        .unwrap_or(rest.len());
    rest[..end].parse().expect("a number")
}

fn run_tool(program: &str, args: &[&str]) -> Option<std::process::Output> {
    match Command::new(program).args(args).output() {
        Ok(output) => Some(output),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => None,
        Err(error) => panic!("{program} could not run: {error}"),
    }
}

fn pdf_path(name: &str) -> std::path::PathBuf {
    std::env::temp_dir().join(format!("prelum-pdf-{}-{name}.pdf", std::process::id()))
}

fn qpdf_check(pdf: &[u8], name: &str) {
    let path = pdf_path(&format!("qpdf-{name}"));
    std::fs::write(&path, pdf).expect("the PDF is written");
    if let Some(output) = run_tool("qpdf", &["--check", path.to_str().unwrap()]) {
        assert!(
            output.status.success(),
            "qpdf --check failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
    }
    let _ = std::fs::remove_file(&path);
}

#[test]
fn type1_widths_fill_unused_codes_from_tfm_metrics() {
    let fonts = MetricFonts {
        library: synthetic_library(),
        widths: vec![(33, 342.36), (40, 250.04)],
    };
    let scene = embedded_text_scene(vec![
        placed(b' ', 5 * PT / 2),
        placed(b'A', 5 * PT),
        placed(b'B', 6 * PT),
    ]);
    let (pdf, _) = write_with(&scene, &fonts);
    let text = String::from_utf8_lossy(&pdf);
    let widths = widths_of(&text);
    assert_eq!(widths.len(), 66 - 32 + 1);
    assert_eq!(widths[0], 250.0, "space uses the layout width");
    assert_eq!(
        widths[1], 342.4,
        "unused code 33 takes its TFM width rounded to a tenth"
    );
    assert_eq!(widths[8], 250.0, "250.04 rounds to one decimal");
    assert_eq!(widths[33], 500.0, "A keeps the layout width");
    assert_eq!(widths[34], 600.0, "B keeps the layout width");
}

#[test]
fn type1_text_is_embedded_whole_with_encoding_and_widths() {
    let library = synthetic_library();
    let scene = embedded_text_scene(vec![
        placed(b'A', 5 * PT),
        placed(b'B', 6 * PT),
        placed(b' ', 5 * PT / 2),
    ]);
    let (pdf, report) = write_with(&scene, &library);
    let (again, report_again) = write_with(&scene, &library);
    assert_eq!(pdf, again, "the embedded font is deterministic");
    assert_eq!(report, report_again);
    assert_eq!(report.glyphs, 3);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Type /Font"));
    assert!(has(&text, "/Subtype /Type1"));
    assert!(has(&text, "/BaseFont /TestFont"));
    assert!(has(&text, "/FontDescriptor"));
    assert!(has(&text, "/FontName /TestFont"));
    assert!(has(&text, "/Flags 4"));
    assert!(has(&text, "/FontBBox [0 0 600 700]"));
    assert!(has(&text, "/ItalicAngle 0"));
    assert!(has(&text, "/Ascent 700"));
    assert!(has(&text, "/Descent 0"));
    assert!(has(&text, "/CapHeight 490"));
    assert!(has(&text, "/StemV 80"));
    assert!(has(&text, "/FontFile"));
    assert!(has(&text, "/Length1 "));
    assert!(has(&text, "/Length2 "));
    assert!(has(&text, "/Length3 0"));
    assert!(has(&text, "/Encoding"));
    assert!(has(&text, "/BaseEncoding /StandardEncoding"));
    assert!(has(&text, "/Differences [32 /space 65 /A /B]"));
    assert!(has(&text, "/FirstChar 32"));
    assert!(has(&text, "/LastChar 66"));
    let widths = widths_of(&text);
    assert_eq!(widths.len(), 66 - 32 + 1);
    assert_eq!(widths[0], 250.0, "space is code 32");
    assert!(widths[1..=32].iter().all(|width| *width == 0.0));
    assert_eq!(widths[33], 500.0, "A is code 65");
    assert_eq!(widths[34], 600.0, "B is code 66");
    assert!(!text.contains("/ToUnicode"));
    assert!(text.contains("BT\n"));
    assert!(text.contains("/F1 9.9626 Tf\n"));
    assert!(text.contains(&format!(
        "1 0 0 1 {} {} Tm\n",
        num(sp_to_bp(2 * PT)),
        num(sp_to_bp(20 * PT) - sp_to_bp(3 * PT))
    )));
    assert!(text.contains("[<41> <42> <20>] TJ\n"));
    assert!(!text.contains(" m\n"), "text is not drawn as outlines");

    let path = pdf_path("embedded");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "AB", "pdftotext reads the embedded text");
    }
    if let Some(output) = run_tool("pdffonts", &[path.to_str().unwrap()]) {
        assert!(
            output.status.success(),
            "pdffonts failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let fonts = String::from_utf8_lossy(&output.stdout);
        let row = fonts
            .lines()
            .find(|line| line.contains("TestFont"))
            .expect("pdffonts lists the embedded font");
        assert!(row.contains("Type 1"), "{row}");
        assert!(row.contains("yes"), "the font is embedded: {row}");
    }
    let _ = std::fs::remove_file(&path);
}

#[test]
fn embedded_text_tj_pins_advances_that_differ_from_the_widths() {
    let library = synthetic_library();
    let scene = embedded_text_scene(vec![
        placed(b'A', 6 * PT),
        placed(b'A', 5 * PT),
        placed(b'B', 5 * PT),
    ]);
    let (pdf, _) = write_with(&scene, &library);
    let text = String::from_utf8_lossy(&pdf);
    let widths = widths_of(&text);
    assert_eq!(widths[33], 600.0, "A takes its TFM width");
    assert_eq!(widths[34], 500.0, "B takes its TFM width");
    assert!(text.contains("[<41> <41> 100 <42>] TJ\n"));
}

#[test]
fn embedded_text_uses_tj_for_x_offsets_and_tm_for_baselines() {
    let library = synthetic_library();
    let mut shifted = placed(b'A', 5 * PT);
    shifted.x_offset = PT / 2;
    let mut raised = placed(b'B', 5 * PT);
    raised.y_offset = PT / 2;
    let scene = embedded_text_scene(vec![placed(b'A', 5 * PT), shifted, raised]);
    let (pdf, _) = write_with(&scene, &library);
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.contains(&format!(
        "1 0 0 1 {} {} Tm\n",
        num(sp_to_bp(2 * PT)),
        num(sp_to_bp(20 * PT) - sp_to_bp(3 * PT))
    )));
    assert!(text.contains("[<41> -50 <41>] TJ\n"));
    assert!(text.contains(&format!(
        "1 0 0 1 {} {} Tm\n",
        num(sp_to_bp(12 * PT)),
        num(sp_to_bp(20 * PT) - sp_to_bp(5 * PT / 2))
    )));
    assert!(text.contains("[<42>] TJ\n"));
}

#[test]
fn embedded_text_in_a_group_keeps_ink_in_the_form_bbox() {
    let library = synthetic_library();
    let mut scene = Scene::default();
    scene.add_font(font(b"testfont", 10 * PT));
    scene.push(Op::Group {
        opacity: 0.5,
        matrix: [1.0, 0.0, 0.0, 1.0, 0.0, 0.0],
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::Text {
        x: 2 * PT,
        y: 3 * PT,
        font: FontId(0),
        width: 5 * PT,
        glyphs: vec![placed(b'A', 5 * PT)],
        text: None,
        matrix: None,
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::EndGroup {
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::PageBreak {
        width: 20 * PT,
        height: 20 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let (pdf, report) = write_with(&scene, &library);
    assert_eq!(report.groups, 1);
    let text = String::from_utf8_lossy(&pdf);
    let values: Vec<f64> = array_after(&text, "/BBox")
        .split_whitespace()
        .map(|word| word.parse().expect("a bbox number"))
        .collect();
    assert_eq!(values.len(), 4);
    assert!(values[2] > values[0], "the bbox has width");
    assert!(values[3] > values[1], "the bbox covers the glyph ink");
}

#[test]
fn an_unencoded_glyph_falls_back_to_outlines_and_reports_no_outline() {
    let library = synthetic_library();
    let scene = embedded_text_scene(vec![placed(b'Z', 5 * PT)]);
    let mut bytes = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &library, &mut bytes),
        Err(Error::NoOutline {
            font: FontId(0),
            code: u32::from(b'Z')
        })
    );
}

#[test]
fn info_is_deterministic_and_has_no_id_or_dates() {
    let scene = rule_page();
    let (pdf, _) = write(&scene);
    let text = String::from_utf8_lossy(&pdf);
    assert!(text.starts_with("%PDF-1.7\n"));
    assert!(has(&text, "/Producer (Prelum 0.0.1)"));
    assert!(!text.contains("/CreationDate"));
    assert!(!text.contains("/ModDate"));
    assert!(!text.contains("/ID"));
}

fn cmr10_fixture() -> Option<Vec<u8>> {
    let paths = [
        std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../../refs/engines/texlive-source/texk/dvipdfm-x/tests/cmr10.pfb"),
        std::path::PathBuf::from(
            "/usr/share/texlive/texmf-dist/fonts/type1/public/amsfonts/cm/cmr10.pfb",
        ),
    ];
    paths.iter().find_map(|path| std::fs::read(path).ok())
}

#[test]
fn cmr10_program_embeds_and_extracts_ligatures() {
    let Some(bytes) = cmr10_fixture() else {
        return;
    };
    let mut library = Library::new();
    library.insert(b"cmr10", &bytes).expect("cmr10 parses");
    let mut scene = Scene::default();
    scene.add_font(font(b"cmr10", 10 * PT));
    scene.push(Op::Text {
        x: 2 * PT,
        y: 3 * PT,
        font: FontId(0),
        width: 39 * PT / 2,
        glyphs: vec![
            placed(b'A', 15 * PT / 2),
            placed(b'B', 7 * PT),
            PlacedGlyph {
                code: 12,
                advance: 5 * PT,
                ..PlacedGlyph::default()
            },
        ],
        text: None,
        matrix: None,
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::PageBreak {
        width: 20 * PT,
        height: 20 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let (pdf, report) = write_with(&scene, &library);
    assert_eq!(report.glyphs, 3);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Type /Font"));
    assert!(has(&text, "/Subtype /Type1"));
    let base_at = text.find("+CMR10").expect("the subset keeps the base name");
    let tag = &text.as_bytes()[base_at - 6..base_at];
    assert!(
        tag.iter().all(u8::is_ascii_uppercase),
        "a six-letter subset tag precedes the base name: {:?}",
        String::from_utf8_lossy(tag)
    );
    assert!(has(&text, "/BaseFont /"));
    assert!(has(&text, "/FontName /"));
    assert!(has(&text, "/FontFile"));
    assert!(has(&text, "/Length1 "));
    assert!(has(&text, "/Length2 "));
    assert!(has(&text, "/Encoding"));
    assert!(has(&text, "/Differences [12 /fi 65 /A /B]"));
    assert!(has(&text, "/FirstChar 12"));
    assert!(has(&text, "/LastChar 66"));
    assert!(!has(&text, "/Omega"), "the subset drops unused glyphs");
    assert!(!has(&text, "/Gamma"), "the subset drops unused glyphs");
    let length1 = number_after(&text, "/Length1 ") as usize;
    let length2 = number_after(&text, "/Length2 ") as usize;
    assert!(
        length1 + length2 < bytes.len(),
        "the subset stream ({length1} + {length2}) is smaller than the whole program ({})",
        bytes.len()
    );
    assert!(has(&text, "/Widths"));
    assert!(!text.contains("/ToUnicode"));

    let path = pdf_path("cmr10");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    let png = path.with_extension("png");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let compact: String = extracted
            .chars()
            .filter(|character| !character.is_whitespace())
            .collect();
        assert!(compact.contains("AB"), "{extracted:?}");
        assert!(
            compact.contains("fi") || compact.contains('\u{fb01}'),
            "{extracted:?}"
        );
    }
    if let Some(output) = run_tool(
        "mutool",
        &[
            "draw",
            "-o",
            png.to_str().unwrap(),
            path.to_str().unwrap(),
        ],
    ) {
        assert!(
            output.status.success(),
            "mutool draw failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let drawn = std::fs::read(&png).expect("mutool drew a PNG");
        assert!(drawn.len() > 100, "the rendered page is not empty");
    }
    let _ = std::fs::remove_file(&png);
    let _ = std::fs::remove_file(&path);
}

struct OutlineOnly<'a>(&'a Library);

impl Fonts for OutlineOnly<'_> {
    fn outline(&self, font: &Font, code: u32) -> Option<Path> {
        prelum_type1::Library::outline(self.0, &font.name, code, font.size)
            .ok()
            .flatten()
    }
}

#[test]
fn cmr10_embedded_and_outline_renders_match() {
    let Some(bytes) = cmr10_fixture() else {
        return;
    };
    let mut library = Library::new();
    library.insert(b"cmr10", &bytes).expect("cmr10 parses");
    let mut scene = Scene::default();
    scene.add_font(font(b"cmr10", 10 * PT));
    let glyphs = vec![
        placed(b'A', 15 * PT / 2),
        placed(b'B', 7 * PT),
        PlacedGlyph {
            code: 12,
            advance: 5 * PT,
            ..PlacedGlyph::default()
        },
    ];
    let width = glyphs.iter().fold(0i32, |sum, glyph| sum + glyph.advance);
    scene.push(Op::Text {
        x: 10 * PT,
        y: 40 * PT,
        font: FontId(0),
        width,
        glyphs,
        text: None,
        matrix: None,
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::PageBreak {
        width: 80 * PT,
        height: 60 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    let (embedded, _) = write_with(&scene, &library);
    let mut outline_bytes = Vec::new();
    let outline = prelum_pdf::write(&scene, &OutlineOnly(&library), &mut outline_bytes)
        .expect("the outline scene writes");
    let _ = outline;
    validate_pdf(&outline_bytes);

    let embedded_path = pdf_path("parity-embedded");
    let outline_path = pdf_path("parity-outline");
    let embedded_png = embedded_path.with_extension("png");
    let outline_png = outline_path.with_extension("png");
    std::fs::write(&embedded_path, &embedded).expect("the embedded PDF is written");
    std::fs::write(&outline_path, &outline_bytes).expect("the outline PDF is written");
    let drawn_embedded = run_tool(
        "mutool",
        &[
            "draw",
            "-r",
            "144",
            "-o",
            embedded_png.to_str().unwrap(),
            embedded_path.to_str().unwrap(),
        ],
    );
    let drawn_outline = run_tool(
        "mutool",
        &[
            "draw",
            "-r",
            "144",
            "-o",
            outline_png.to_str().unwrap(),
            outline_path.to_str().unwrap(),
        ],
    );
    if drawn_embedded.is_some() && drawn_outline.is_some() {
        let load = |path: &std::path::Path| -> (u32, u32, Vec<u8>) {
            let data = std::fs::read(path).expect("the PNG is written");
            let image = image::load_from_memory_with_format(&data, image::ImageFormat::Png)
                .expect("mutool writes PNG")
                .to_rgb8();
            (image.width(), image.height(), image.into_raw())
        };
        let (w1, h1, a) = load(&embedded_png);
        let (w2, h2, b) = load(&outline_png);
        assert_eq!((w1, h1), (w2, h2), "the two pages have the same size");
        let mut ink_embedded = 0usize;
        let mut ink_outline = 0usize;
        let mut box_a = [u32::MAX, u32::MAX, 0, 0];
        let mut box_b = [u32::MAX, u32::MAX, 0, 0];
        for (index, (pa, pb)) in a.chunks_exact(3).zip(b.chunks_exact(3)).enumerate() {
            let x = (index as u32) % w1;
            let y = (index as u32) / w1;
            if pa.iter().all(|&value| value < 200) {
                ink_embedded += 1;
                box_a[0] = box_a[0].min(x);
                box_a[1] = box_a[1].min(y);
                box_a[2] = box_a[2].max(x);
                box_a[3] = box_a[3].max(y);
            }
            if pb.iter().all(|&value| value < 200) {
                ink_outline += 1;
                box_b[0] = box_b[0].min(x);
                box_b[1] = box_b[1].min(y);
                box_b[2] = box_b[2].max(x);
                box_b[3] = box_b[3].max(y);
            }
        }
        assert!(ink_embedded > 0, "the embedded glyphs render ink");
        assert!(ink_outline > 0, "the outline glyphs render ink");
        for (left, right) in box_a.iter().zip(&box_b) {
            assert!(
                (*left as i32 - *right as i32).abs() <= 1,
                "the ink boxes match: embedded {box_a:?}, outline {box_b:?}"
            );
        }
    }
    let _ = std::fs::remove_file(&embedded_path);
    let _ = std::fs::remove_file(&outline_path);
    let _ = std::fs::remove_file(&embedded_png);
    let _ = std::fs::remove_file(&outline_png);
}

fn test_font_pfa() -> Vec<u8> {
    let pfb = test_font_program();
    let mut at = 0usize;
    let mut clear = Vec::new();
    let mut binary = Vec::new();
    while at + 6 <= pfb.len() {
        assert_eq!(pfb[at], 0x80);
        let kind = pfb[at + 1];
        let length = u32::from_le_bytes([pfb[at + 2], pfb[at + 3], pfb[at + 4], pfb[at + 5]])
            as usize;
        let body = &pfb[at + 6..at + 6 + length];
        match kind {
            1 if binary.is_empty() => clear.extend_from_slice(body),
            2 => binary.extend_from_slice(body),
            _ => {}
        }
        at += 6 + length;
    }
    let mut out = clear;
    for byte in binary {
        out.extend_from_slice(format!("{byte:02x}").as_bytes());
    }
    out.extend_from_slice(
        b"\n0000000000000000000000000000000000000000000000000000000000000000\ncleartomark\n",
    );
    out
}

#[test]
fn a_pfa_program_embeds_like_a_pfb() {
    let mut pfa_library = Library::new();
    pfa_library
        .insert(b"testfont", &test_font_pfa())
        .expect("the PFA parses");
    let scene = embedded_text_scene(vec![placed(b'A', 5 * PT), placed(b'B', 6 * PT)]);
    let (pfb_pdf, pfa_pdf) = {
        let (pfb_pdf, _) = write_with(&scene, &synthetic_library());
        let (pfa_pdf, _) = write_with(&scene, &pfa_library);
        (pfb_pdf, pfa_pdf)
    };
    let text = String::from_utf8_lossy(&pfa_pdf);
    assert!(has(&text, "/FontFile"));
    assert!(has(&text, "/Length1 "));
    assert!(has(&text, "/Length2 "));
    assert_eq!(pfb_pdf, pfa_pdf, "PFA and PFB normalize to the same stream");
}

#[test]
fn an_encoding_override_chooses_the_glyph_names() {
    let mut names: Vec<Option<Box<[u8]>>> = vec![None; 256];
    names[32] = Some(b"space".to_vec().into_boxed_slice());
    names[65] = Some(b"B".to_vec().into_boxed_slice());
    names[66] = Some(b"A".to_vec().into_boxed_slice());
    let mut library = Library::new();
    library
        .insert_with_encoding(b"testfont", &test_font_program(), &names)
        .expect("the font parses with the encoding");
    let scene = embedded_text_scene(vec![placed(b'A', 6 * PT), placed(b'B', 5 * PT)]);
    let (pdf, _) = write_with(&scene, &library);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Differences [32 /space 65 /B /A]"));
    let widths = widths_of(&text);
    assert_eq!(widths[33], 600.0, "code 65 is the B glyph");
    assert_eq!(widths[34], 500.0, "code 66 is the A glyph");
    let path = pdf_path("encoding-override");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(output.status.success());
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "BA");
    }
    let _ = std::fs::remove_file(&path);
}

fn glyph_busy(width: i32, height: i32) -> Vec<u8> {
    let mut cs = Vec::new();
    cs_num(&mut cs, 0);
    cs_num(&mut cs, width);
    cs_op(&mut cs, 13);
    for step in 0..24 {
        cs_num(&mut cs, step * 10);
        cs_num(&mut cs, 0);
        cs_op(&mut cs, 21);
        cs_num(&mut cs, width);
        cs_num(&mut cs, 0);
        cs_op(&mut cs, 5);
        cs_num(&mut cs, 0);
        cs_num(&mut cs, height);
        cs_op(&mut cs, 5);
        cs_num(&mut cs, -width);
        cs_num(&mut cs, 0);
        cs_op(&mut cs, 5);
        cs_op(&mut cs, 9);
    }
    cs_op(&mut cs, 14);
    cs
}

fn subset_font_program() -> Vec<u8> {
    let clear = concat!(
        "%!PS-AdobeFont-1.0: SubsetFont 1.0\n",
        "/FontName /SubsetFont def\n",
        "/FontInfo 3 dict dup begin\n",
        "/FullName (Subset Font) readonly def\n",
        "/ItalicAngle 0 def\n",
        "end readonly def\n",
        "/FontMatrix [0.001 0 0 0.001 0 0] readonly def\n",
        "/FontBBox {0 0 600 700} readonly def\n",
        "/Encoding 256 array\n",
        "0 1 255 {1 index exch /.notdef put} for\n",
        "dup 32 /space put\n",
        "dup 65 /A put\n",
        "dup 66 /B put\n",
        "dup 67 /C put\n",
        "readonly def\n",
        "currentfile eexec\n",
    );
    let glyphs: [(&[u8], Vec<u8>); 5] = [
        (b".notdef", glyph_space(500)),
        (b"A", glyph_square(500, 700)),
        (b"B", glyph_square(600, 600)),
        (b"C", glyph_busy(600, 600)),
        (b"space", glyph_space(250)),
    ];
    let mut plain = Vec::new();
    plain.extend_from_slice(b"dup/Private 8 dict dup begin\n");
    plain.extend_from_slice(b"/RD{string currentfile exch readstring pop}def\n");
    plain.extend_from_slice(b"/Subrs 0 array\n");
    plain.extend_from_slice(b"/CharStrings 5 dict dup begin\n");
    for (name, charstring) in glyphs {
        let blob = charstring_blob(&charstring);
        plain.push(b'/');
        plain.extend_from_slice(name);
        plain.extend_from_slice(format!(" {} RD ", blob.len()).as_bytes());
        plain.extend_from_slice(&blob);
        plain.extend_from_slice(b" ND\n");
    }
    plain.extend_from_slice(b"end end\n");
    let mut encrypted = vec![0u8; 4];
    encrypted.extend_from_slice(&plain);
    let encrypted = encrypt(&encrypted, 55_665);
    let mut out = Vec::new();
    pfb_segment(&mut out, 1, clear.as_bytes());
    pfb_segment(&mut out, 2, &encrypted);
    pfb_segment(&mut out, 3, b"");
    out
}

fn pfb_parts(program: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let mut at = 0usize;
    let mut clear = Vec::new();
    let mut binary = Vec::new();
    while at + 6 <= program.len() && program[at] == 0x80 {
        let kind = program[at + 1];
        let length = u32::from_le_bytes([
            program[at + 2],
            program[at + 3],
            program[at + 4],
            program[at + 5],
        ]) as usize;
        let body = &program[at + 6..at + 6 + length];
        match kind {
            1 if binary.is_empty() => clear.extend_from_slice(body),
            2 => binary.extend_from_slice(body),
            _ => {}
        }
        at += 6 + length;
        if kind == 3 {
            break;
        }
    }
    (clear, binary)
}

fn pfb_wrap(clear: &[u8], binary: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    pfb_segment(&mut out, 1, clear);
    pfb_segment(&mut out, 2, binary);
    pfb_segment(&mut out, 3, b"");
    out
}

fn find_bytes(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || needle.len() > haystack.len() {
        return None;
    }
    haystack
        .windows(needle.len())
        .position(|window| window == needle)
}

fn number_in_bytes(data: &[u8], key: &[u8]) -> f64 {
    let at = find_bytes(data, key).expect("the key is there") + key.len();
    let rest = &data[at..];
    let start = rest
        .iter()
        .position(|byte| !byte.is_ascii_whitespace())
        .unwrap_or(rest.len());
    let rest = &rest[start..];
    let end = rest
        .iter()
        .position(|byte| !(byte.is_ascii_digit() || *byte == b'.' || *byte == b'-'))
        .unwrap_or(rest.len());
    std::str::from_utf8(&rest[..end])
        .expect("an ASCII number")
        .parse()
        .expect("a number")
}

fn font_stream_parts(pdf: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let key = find_bytes(pdf, b"/Length1").expect("a Type 1 font stream");
    let dict_start = pdf[..key]
        .windows(2)
        .rposition(|window| window == b"<<")
        .expect("a stream dictionary");
    let stream_rel = find_bytes(&pdf[key..], b"stream\n").expect("a stream");
    let dict = &pdf[dict_start..key + stream_rel];
    let length1 = number_in_bytes(dict, b"/Length1") as usize;
    let length2 = number_in_bytes(dict, b"/Length2") as usize;
    let stream_at = key + stream_rel + b"stream\n".len();
    let payload = &pdf[stream_at..stream_at + length1 + length2];
    (payload[..length1].to_vec(), payload[length1..].to_vec())
}

#[test]
fn type1_subsetting_keeps_only_used_glyphs() {
    let mut library = Library::new();
    library
        .insert(b"testfont", &subset_font_program())
        .expect("the subset font parses");
    let scene = embedded_text_scene(vec![placed(b'A', 5 * PT), placed(b'B', 6 * PT)]);
    let (pdf, report) = write_with(&scene, &library);
    let (again, _) = write_with(&scene, &library);
    assert_eq!(pdf, again, "the subset is deterministic");
    assert_eq!(report.glyphs, 2);
    let text = String::from_utf8_lossy(&pdf);
    let base_at = text.find("+SubsetFont").expect("a subset tag precedes the name");
    let tag = &text.as_bytes()[base_at - 6..base_at];
    assert!(
        tag.iter().all(u8::is_ascii_uppercase),
        "the subset tag is six capitals: {:?}",
        String::from_utf8_lossy(tag)
    );
    assert!(has(&text, "/BaseFont /"));
    assert!(has(&text, "/FontDescriptor"));
    assert!(has(&text, "/FontFile"));
    assert!(has(&text, "/Length3 0"));
    assert!(has(&text, "/Differences [65 /A /B]"));
    assert!(has(&text, "/FirstChar 65"));
    assert!(has(&text, "/LastChar 66"));
    let widths = widths_of(&text);
    assert_eq!(widths, vec![500.0, 600.0], "only the used codes have widths");
    let whole = subset_font_program();
    let length1 = number_after(&text, "/Length1") as usize;
    let length2 = number_after(&text, "/Length2") as usize;
    assert!(
        length1 + length2 < whole.len(),
        "the subset stream ({length1} + {length2}) is smaller than the whole program ({})",
        whole.len()
    );
    let (clear_part, binary_part) = font_stream_parts(&pdf);
    let parsed = prelum_type1::Type1::parse(&pfb_wrap(&clear_part, &binary_part))
        .expect("the embedded subset parses");
    assert_eq!(parsed.encoding()[65].as_deref(), Some(&b"A"[..]));
    assert_eq!(parsed.encoding()[66].as_deref(), Some(&b"B"[..]));
    assert_eq!(parsed.encoding()[67], None, "the unused C glyph is dropped");
    assert_eq!(parsed.encoding()[32], None, "the unused space glyph is dropped");
    assert!(parsed.outline_units(65).expect("A outlines").is_some());
    assert!(parsed.outline_units(66).expect("B outlines").is_some());
    assert!(parsed
        .outline_units(67)
        .expect("C is not in the subset")
        .is_none());

    let path = pdf_path("subset");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "AB", "pdftotext reads the subset text");
    }
    if let Some(output) = run_tool("pdffonts", &[path.to_str().unwrap()]) {
        assert!(
            output.status.success(),
            "pdffonts failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let fonts = String::from_utf8_lossy(&output.stdout);
        let row = fonts
            .lines()
            .find(|line| line.contains("SubsetFont"))
            .expect("pdffonts lists the subset font");
        assert!(row.contains("Type 1"), "{row}");
        assert!(row.contains("yes"), "the subset is embedded: {row}");
    }
    let _ = std::fs::remove_file(&path);
}

#[test]
fn type1_subsetting_falls_back_when_a_program_cannot_be_subset() {
    // The synthetic program has no `.notdef` glyph, so the subsetter declines
    // it and the whole program is embedded under its own name.
    let library = synthetic_library();
    let scene = embedded_text_scene(vec![
        placed(b'A', 5 * PT),
        placed(b'B', 6 * PT),
        placed(b' ', 5 * PT / 2),
    ]);
    let (pdf, _) = write_with(&scene, &library);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/BaseFont /TestFont"));
    assert!(!text.contains("+TestFont"));
    assert!(has(&text, "/FontName /TestFont"));
    assert!(has(&text, "/Differences [32 /space 65 /A /B]"));
    let (clear_part, binary_part) = font_stream_parts(&pdf);
    let (whole_clear, whole_binary) = pfb_parts(&test_font_program());
    assert_eq!(clear_part, whole_clear);
    assert_eq!(binary_part, whole_binary);
}

fn cff_fixture() -> Option<Vec<u8>> {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join(
        "../../../refs/engines/texlive-source/texk/dvisvgm/dvisvgm-src/tests/data/lmmono12-regular.otf",
    );
    std::fs::read(path).ok()
}

fn truetype_fixture() -> Option<Vec<u8>> {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join(
        "../../../refs/engines/texlive-source/texk/ttfdump/tests/FonetikaDaniaIwonaeRegular.ttf",
    );
    std::fs::read(path).ok()
}

struct OpenTypeFixture<'a> {
    data: &'a [u8],
    names: &'a [(u16, &'a [u8])],
}

impl Fonts for OpenTypeFixture<'_> {
    fn outline(&self, _font: &Font, _code: u32) -> Option<Path> {
        None
    }

    fn open_type_program(&self, _font: &Font) -> Option<prelum_pdf::OpenTypeProgram<'_>> {
        Some(prelum_pdf::OpenTypeProgram { data: self.data })
    }

    fn open_type_glyph_id(&self, _font: &Font, code: u32) -> Option<u16> {
        u16::try_from(code).ok()
    }

    fn open_type_glyph_name(&self, _font: &Font, glyph: u16) -> Option<&[u8]> {
        self.names
            .iter()
            .find(|(id, _)| *id == glyph)
            .map(|(_, name)| *name)
    }
}

fn glyph_id_text_scene(name: &[u8], codes: &[u32]) -> Scene {
    let mut scene = Scene::default();
    scene.add_font_in(font(name, 10 * PT), CodeSpace::GlyphId);
    let glyphs: Vec<PlacedGlyph> = codes
        .iter()
        .map(|&code| PlacedGlyph {
            code,
            advance: 6 * PT,
            ..PlacedGlyph::default()
        })
        .collect();
    let width = 6 * PT * i32::try_from(codes.len()).expect("a small run");
    scene.push(Op::Text {
        x: 2 * PT,
        y: 5 * PT,
        font: FontId(0),
        width,
        glyphs,
        text: None,
        matrix: None,
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::PageBreak {
        width: 30 * PT,
        height: 12 * PT,
        span: SourceSpan::SYNTHETIC,
    });
    scene
}

fn sfnt_table_range(data: &[u8], tag: &[u8; 4]) -> Option<(usize, usize)> {
    if data.len() < 12 {
        return None;
    }
    let count = usize::from(u16::from_be_bytes([data[4], data[5]]));
    for index in 0..count {
        let at = 12 + 16 * index;
        let entry = data.get(at..at + 16)?;
        if &entry[..4] != tag {
            continue;
        }
        let offset = u32::from_be_bytes(entry[8..12].try_into().ok()?) as usize;
        let length = u32::from_be_bytes(entry[12..16].try_into().ok()?) as usize;
        return Some((offset, length));
    }
    None
}

fn embedded_font_program(pdf: &[u8]) -> Vec<u8> {
    let document = torcular_syntax::lopdf::Document::load_mem(pdf).expect("the PDF parses");
    for object in document.objects.values() {
        let torcular_syntax::Object::Stream(stream) = object else {
            continue;
        };
        if stream.dict.get(b"Length1").is_ok() {
            continue;
        }
        let open_type_subtype = stream
            .dict
            .get(b"Subtype")
            .ok()
            .and_then(|value| value.as_name().ok())
            .is_some_and(|name| name == b"OpenType");
        let plain = stream
            .get_plain_content()
            .expect("the font stream decodes");
        let sfnt = plain
            .get(..4)
            .is_some_and(|version| matches!(version, [0, 1, 0, 0] | b"OTTO" | b"true" | b"typ1"));
        if open_type_subtype || sfnt {
            return plain;
        }
    }
    panic!("no embedded OpenType/TrueType font stream");
}

fn verify_sfnt_checksums(data: &[u8]) {
    assert!(data.len() >= 12 && data.len() % 4 == 0, "a word-padded sfnt");
    assert!(matches!(
        &data[..4],
        [0, 1, 0, 0] | b"OTTO" | b"true" | b"typ1"
    ));
    let count = usize::from(u16::from_be_bytes([data[4], data[5]]));
    assert!(count >= 6, "the subset keeps the required tables");
    let mut saw_head = false;
    for index in 0..count {
        let at = 12 + 16 * index;
        let tag = &data[at..at + 4];
        let checksum = u32::from_be_bytes(data[at + 4..at + 8].try_into().unwrap());
        let offset = u32::from_be_bytes(data[at + 8..at + 12].try_into().unwrap()) as usize;
        let length = u32::from_be_bytes(data[at + 12..at + 16].try_into().unwrap()) as usize;
        assert_eq!(offset % 4, 0, "a table starts on a word boundary");
        assert!(offset + length <= data.len());
        let mut table = data[offset..offset + length].to_vec();
        if tag == b"head" {
            saw_head = true;
            assert!(table.len() >= 54);
            table[8..12].copy_from_slice(&[0, 0, 0, 0]);
        }
        while table.len() % 4 != 0 {
            table.push(0);
        }
        let sum = table.chunks_exact(4).fold(0u32, |sum, chunk| {
            sum.wrapping_add(u32::from_be_bytes(chunk.try_into().unwrap()))
        });
        assert_eq!(
            sum, checksum,
            "table checksum for {}",
            String::from_utf8_lossy(tag)
        );
        if index > 0 {
            let previous = 12 + 16 * (index - 1);
            assert!(
                &data[previous..previous + 4] < tag,
                "table tags are sorted"
            );
        }
    }
    assert!(saw_head, "the subset has a head table");
    let total = data.chunks_exact(4).fold(0u32, |sum, chunk| {
        sum.wrapping_add(u32::from_be_bytes(chunk.try_into().unwrap()))
    });
    assert_eq!(
        total, 0xB1B0_AFBA,
        "head.checkSumAdjustment balances the sfnt"
    );
}

fn assert_subset_base_name(text: &str, base_name: &str) {
    let marked = format!("+{base_name}");
    let at = text
        .find(&marked)
        .expect("a subset tag precedes the base name");
    let start = at.checked_sub(6).expect("a six-letter tag before the name");
    let tag = &text.as_bytes()[start..at];
    assert!(
        tag.iter().all(u8::is_ascii_uppercase),
        "the subset tag is six capitals: {:?}",
        String::from_utf8_lossy(tag)
    );
    assert!(has(text, "/BaseFont /"));
    assert!(has(text, "/FontName /"));
    assert_eq!(
        text.matches(&marked).count(),
        3,
        "Type0, CIDFont and FontDescriptor carry the subset name"
    );
    let subset_name = &text[start..at + marked.len()];
    assert!(has(text, &format!("/BaseFont /{subset_name}")));
    assert!(has(text, &format!("/FontName /{subset_name}")));
    assert!(!has(text, &format!("/BaseFont /{base_name}")));
}

fn composite_fixture() -> Option<Vec<u8>> {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join(
        "../../../refs/engines/texlive-source/libs/harfbuzz/harfbuzz-src/src/wasm/sample/c/test.ttf",
    );
    std::fs::read(path).ok()
}

#[test]
fn open_type_cff_is_embedded_as_identity_type0_with_to_unicode() {
    let Some(data) = cff_fixture() else {
        return;
    };
    let fixture = OpenTypeFixture {
        data: &data,
        names: &[(27, b"A"), (34, b"B"), (55, b"f"), (66, b"i")],
    };
    let scene = glyph_id_text_scene(b"lmmono12-regular.otf", &[27, 34, 55, 66]);
    let mut pdf = Vec::new();
    let report = prelum_pdf::write(&scene, &fixture, &mut pdf).expect("the OpenType scene writes");
    validate_pdf(&pdf);
    qpdf_check(&pdf, "opentype-cff");
    assert_eq!(report.glyphs, 4);
    let mut again = Vec::new();
    prelum_pdf::write(&scene, &fixture, &mut again).expect("the OpenType scene writes again");
    assert_eq!(pdf, again, "the embedded OpenType font is deterministic");
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Subtype /Type0"));
    assert!(has(&text, "/Encoding /Identity-H"));
    assert!(has(&text, "/DescendantFonts"));
    assert!(has(&text, "/Subtype /CIDFontType0"));
    assert!(has(
        &text,
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >>"
    ));
    assert_subset_base_name(&text, "LMMono12-Regular");
    assert!(has(&text, "/FontDescriptor"));
    assert!(has(&text, "/FontFile3"));
    assert!(has(&text, "/Subtype /OpenType"));
    assert!(has(&text, "/DW 1000"));
    assert!(has(
        &text,
        "/W [27 [600] 34 [600] 55 [600] 66 [600]]"
    ));
    assert!(has(&text, "/ToUnicode"));
    assert!(has(&text, "/CMapName /Adobe-Identity-UCS"));
    assert!(has(&text, "<0000> <FFFF>"));
    assert!(has(&text, "<001B> <0041>"));
    assert!(has(&text, "<0022> <0042>"));
    assert!(has(&text, "<0037> <0066>"));
    assert!(has(&text, "<0042> <0069>"));
    assert!(text.contains("/F1 9.9626 Tf\n"));
    assert!(text.contains("BT\n"));
    assert!(text.contains(" TJ\n"));
    assert!(!text.contains(" m\n"), "text is not drawn as outlines");

    let embedded = embedded_font_program(&pdf);
    verify_sfnt_checksums(&embedded);
    assert!(
        embedded.len() * 2 < data.len(),
        "the subset CFF program ({}) is smaller than the whole ({})",
        embedded.len(),
        data.len()
    );
    assert!(sfnt_table_range(&embedded, b"CFF ").is_some());
    for tag in [b"head", b"hhea", b"hmtx", b"maxp", b"OS/2", b"name", b"post"] {
        assert!(
            sfnt_table_range(&embedded, tag).is_some(),
            "the CFF subset keeps {}",
            String::from_utf8_lossy(tag)
        );
    }
    for tag in [b"cmap", b"GSUB", b"GPOS"] {
        assert!(
            sfnt_table_range(&embedded, tag).is_none(),
            "the CFF subset drops {}",
            String::from_utf8_lossy(tag)
        );
    }
    let original = prelum_font_otf::Font::parse(&data).expect("the fixture parses");
    let subset_font = prelum_font_otf::Font::parse(&embedded).expect("the subset CFF parses");
    assert_eq!(subset_font.len(), original.len(), "glyph ids are preserved");
    for gid in [27u16, 34, 55, 66] {
        assert_eq!(subset_font.advance(gid), original.advance(gid));
        assert_eq!(subset_font.glyph_name(gid), original.glyph_name(gid));
        assert_eq!(
            subset_font.outline_units(gid).expect("the subset outline"),
            original.outline_units(gid).expect("the original outline")
        );
    }
    let unused = (1u16..)
        .find(|&gid| {
            ![27u16, 34, 55, 66].contains(&gid)
                && original
                    .outline_units(gid)
                    .ok()
                    .flatten()
                    .is_some_and(|outline| !outline.segments.is_empty())
        })
        .expect("the fixture has an unused outlined glyph");
    let emptied = subset_font
        .outline_units(unused)
        .expect("the unused glyph still reads")
        .expect("the glyph id exists");
    assert!(
        emptied.segments.is_empty(),
        "unused glyph {unused} was emptied"
    );

    let path = pdf_path("opentype-cff");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "ABfi", "pdftotext reads the ToUnicode CMap");
    }
    if let Some(output) = run_tool("pdffonts", &[path.to_str().unwrap()]) {
        assert!(
            output.status.success(),
            "pdffonts failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let fonts = String::from_utf8_lossy(&output.stdout);
        let row = fonts
            .lines()
            .find(|line| line.contains("LMMono12-Regular"))
            .expect("pdffonts lists the embedded OpenType font");
        assert!(row.contains("CID Type 0C"), "{row}");
        assert!(row.contains("Identity-H"), "{row}");
        assert!(
            row.matches("yes").count() >= 3,
            "the subset is embedded, marked sub and carries a ToUnicode map: {row}"
        );
    }
    let png = path.with_extension("png");
    if let Some(output) = run_tool(
        "mutool",
        &[
            "draw",
            "-o",
            png.to_str().unwrap(),
            path.to_str().unwrap(),
        ],
    ) {
        assert!(
            output.status.success(),
            "mutool draw failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let drawn = std::fs::read(&png).expect("mutool drew a PNG");
        assert!(drawn.len() > 100, "the rendered page is not empty");
    }
    let _ = std::fs::remove_file(&png);
    let _ = std::fs::remove_file(&path);
}

#[test]
fn open_type_truetype_uses_fontfile2_and_identity_cid_map() {
    let Some(data) = truetype_fixture() else {
        return;
    };
    let fixture = OpenTypeFixture {
        data: &data,
        names: &[(7, b"A"), (8, b"B"), (23, b"f"), (26, b"i")],
    };
    let scene = glyph_id_text_scene(b"FonetikaDaniaIwonaeRegular.ttf", &[7, 8, 23, 26]);
    let mut pdf = Vec::new();
    prelum_pdf::write(&scene, &fixture, &mut pdf).expect("the TrueType scene writes");
    validate_pdf(&pdf);
    qpdf_check(&pdf, "opentype-ttf");
    let mut again = Vec::new();
    prelum_pdf::write(&scene, &fixture, &mut again).expect("the TrueType scene writes again");
    assert_eq!(pdf, again, "the TrueType subset is deterministic");
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Subtype /Type0"));
    assert!(has(&text, "/Encoding /Identity-H"));
    assert!(has(&text, "/Subtype /CIDFontType2"));
    assert_subset_base_name(&text, "FonetikaDaniaIwonaeRegular");
    assert!(has(&text, "/FontFile2"));
    assert!(has(&text, "/CIDToGIDMap /Identity"));
    assert!(has(&text, "/W [7 [600 600] 23 [600] 26 [600]]"));
    assert!(has(&text, "/ToUnicode"));
    assert!(has(&text, "<0007> <0041>"));
    assert!(has(&text, "<0017> <0066>"));
    assert!(has(&text, "<001A> <0069>"));

    let embedded = embedded_font_program(&pdf);
    verify_sfnt_checksums(&embedded);
    assert!(
        embedded.len() * 2 < data.len(),
        "the subset TrueType program ({}) is smaller than the whole ({})",
        embedded.len(),
        data.len()
    );
    for tag in [
        b"glyf", b"loca", b"head", b"hhea", b"hmtx", b"maxp", b"OS/2", b"name", b"post",
        b"cvt ", b"gasp",
    ] {
        assert!(
            sfnt_table_range(&embedded, tag).is_some(),
            "the TrueType subset keeps {}",
            String::from_utf8_lossy(tag)
        );
    }
    for tag in [b"cmap", b"GSUB", b"GPOS"] {
        assert!(
            sfnt_table_range(&embedded, tag).is_none(),
            "the TrueType subset drops {}",
            String::from_utf8_lossy(tag)
        );
    }
    let original = prelum_font_otf::Font::parse(&data).expect("the fixture parses");
    let subset_font = prelum_font_otf::Font::parse(&embedded).expect("the subset TrueType parses");
    assert_eq!(subset_font.len(), original.len(), "glyph ids are preserved");
    for gid in [7u16, 8, 23, 26] {
        assert_eq!(subset_font.advance(gid), original.advance(gid));
        assert_eq!(subset_font.glyph_name(gid), original.glyph_name(gid));
        assert_eq!(
            subset_font.outline_units(gid).expect("the subset outline"),
            original.outline_units(gid).expect("the original outline")
        );
    }
    let unused = (1u16..)
        .find(|&gid| {
            ![7u16, 8, 23, 26].contains(&gid)
                && original
                    .outline_units(gid)
                    .ok()
                    .flatten()
                    .is_some_and(|outline| !outline.segments.is_empty())
        })
        .expect("the fixture has an unused outlined glyph");
    let emptied = subset_font
        .outline_units(unused)
        .expect("the unused glyph still reads")
        .expect("the glyph id exists");
    assert!(
        emptied.segments.is_empty(),
        "unused glyph {unused} was emptied"
    );

    let path = pdf_path("opentype-ttf");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "ABfi", "pdftotext reads the TrueType ToUnicode map");
    }
    if let Some(output) = run_tool("pdffonts", &[path.to_str().unwrap()]) {
        assert!(
            output.status.success(),
            "pdffonts failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let fonts = String::from_utf8_lossy(&output.stdout);
        let row = fonts
            .lines()
            .find(|line| line.contains("FonetikaDaniaIwonaeRegular"))
            .expect("pdffonts lists the embedded TrueType font");
        assert!(row.contains("CID TrueType"), "{row}");
        assert!(row.contains("Identity-H"), "{row}");
        assert!(
            row.matches("yes").count() >= 3,
            "the subset is embedded, marked sub and carries a ToUnicode map: {row}"
        );
    }
    let png = path.with_extension("png");
    if let Some(output) = run_tool(
        "mutool",
        &[
            "draw",
            "-o",
            png.to_str().unwrap(),
            path.to_str().unwrap(),
        ],
    ) {
        assert!(
            output.status.success(),
            "mutool draw failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let drawn = std::fs::read(&png).expect("mutool drew a PNG");
        assert!(drawn.len() > 100, "the rendered page is not empty");
    }
    let _ = std::fs::remove_file(&png);
    let _ = std::fs::remove_file(&path);
}

#[test]
fn truetype_subsetting_keeps_composite_components() {
    let Some(data) = composite_fixture() else {
        return;
    };
    let composite_gid = 30u16;
    let component_gid = 18u16;
    let fixture = OpenTypeFixture {
        data: &data,
        names: &[],
    };
    let scene = glyph_id_text_scene(b"test.ttf", &[u32::from(composite_gid)]);
    let mut pdf = Vec::new();
    prelum_pdf::write(&scene, &fixture, &mut pdf).expect("the composite scene writes");
    validate_pdf(&pdf);
    qpdf_check(&pdf, "opentype-composite");
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Subtype /CIDFontType2"));
    assert_subset_base_name(&text, "Roboto-Regular");

    let embedded = embedded_font_program(&pdf);
    verify_sfnt_checksums(&embedded);
    assert!(
        embedded.len() * 2 < data.len(),
        "the subset ({}) is much smaller than the whole ({})",
        embedded.len(),
        data.len()
    );
    let original = prelum_font_otf::Font::parse(&data).expect("the composite fixture parses");
    let subset_font = prelum_font_otf::Font::parse(&embedded).expect("the subset parses");
    let original_outline = original
        .outline_units(composite_gid)
        .expect("the original composite outlines")
        .expect("the composite glyph exists");
    let subset_outline = subset_font
        .outline_units(composite_gid)
        .expect("the subset composite outlines")
        .expect("the composite glyph exists");
    assert!(!original_outline.segments.is_empty());
    assert_eq!(
        subset_outline, original_outline,
        "the composite glyph and the component glyphs it pulls in survive"
    );
    assert_eq!(
        subset_font.outline_units(component_gid).expect("the component outlines"),
        original
            .outline_units(component_gid)
            .expect("the original component outlines"),
        "the component glyph referenced only by the composite is kept"
    );
    let unused = (1u16..)
        .find(|&gid| {
            gid != component_gid
                && gid != composite_gid
                && original
                    .outline_units(gid)
                    .ok()
                    .flatten()
                    .is_some_and(|outline| !outline.segments.is_empty())
        })
        .expect("the fixture has an unrelated outlined glyph");
    let emptied = subset_font
        .outline_units(unused)
        .expect("the unrelated glyph still reads")
        .expect("the glyph id exists");
    assert!(
        emptied.segments.is_empty(),
        "unrelated glyph {unused} was emptied"
    );
}

#[test]
fn open_type_subsetting_falls_back_when_the_license_forbids_it() {
    let Some(data) = cff_fixture() else {
        return;
    };
    let (offset, length) = sfnt_table_range(&data, b"OS/2").expect("the fixture has OS/2");
    assert!(length >= 10);
    let current = u16::from_be_bytes([data[offset + 8], data[offset + 9]]);
    let mut modified = data.clone();
    modified[offset + 8..offset + 10].copy_from_slice(&(current | 0x0100).to_be_bytes());
    let fixture = OpenTypeFixture {
        data: &modified,
        names: &[(27, b"A"), (34, b"B"), (55, b"f"), (66, b"i")],
    };
    let scene = glyph_id_text_scene(b"lmmono12-regular.otf", &[27, 34, 55, 66]);
    let mut pdf = Vec::new();
    prelum_pdf::write(&scene, &fixture, &mut pdf).expect("the whole-program scene writes");
    validate_pdf(&pdf);
    qpdf_check(&pdf, "opentype-no-subsetting");
    let text = String::from_utf8_lossy(&pdf);
    assert!(
        !text.contains("+LMMono12-Regular"),
        "no subset tag is written when the license forbids subsetting"
    );
    assert!(has(&text, "/BaseFont /LMMono12-Regular"));
    assert!(has(&text, "/FontName /LMMono12-Regular"));
    let embedded = embedded_font_program(&pdf);
    assert_eq!(
        embedded, modified,
        "the whole program is embedded byte for byte"
    );

    let path = pdf_path("opentype-no-subsetting");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "ABfi");
    }
    let _ = std::fs::remove_file(&path);
}

fn write_options(
    scene: &Scene,
    fonts: &dyn Fonts,
    options: &prelum_pdf::WriteOptions,
) -> Result<Vec<u8>, Error> {
    let mut bytes = Vec::new();
    prelum_pdf::write_with(scene, fonts, options, &mut bytes)?;
    Ok(bytes)
}

#[test]
fn non_ascii_text_strings_use_utf16be_hex() {
    let scene = multi_page(vec![(Vec::new(), bp(100.0), bp(100.0))]);
    let options = prelum_pdf::WriteOptions {
        compress: false,
        version: prelum_pdf::PdfVersion::default(),
        metadata: prelum_pdf::Metadata {
            title: Some("Caf\u{e9} \u{4e2d}\u{6587}".to_string()),
            author: Some("A (B) \\ C".to_string()),
            subject: Some("line\nbreak".to_string()),
            keywords: None,
            creator: None,
        },
        language: Some("zh-CN".to_string()),
        annotations: vec![prelum_pdf::LinkAnnotation {
            page: 1,
            rect: [bp(1.0), bp(1.0), bp(10.0), bp(10.0)],
            target: prelum_pdf::LinkTarget::Uri("https://example.com/caf\u{e9}".to_string()),
            border: None,
        }],
        outlines: vec![prelum_pdf::OutlineEntry {
            title: "\u{00e9}chapter".to_string(),
            destination: prelum_pdf::Destination::Page(1),
            children: Vec::new(),
        }],
    };
    let pdf = write_options(&scene, &TestFonts, &options).expect("the scene writes");
    validate_pdf(&pdf);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Title <FEFF00430061006600E900204E2D6587>"));
    assert!(has(&text, "/Author (A (B) \\\\ C)"));
    assert!(has(&text, "/Subject <FEFF006C0069006E0065000A0062007200650061006B>"));
    assert!(has(&text, "/Lang (zh-CN)"));
    assert!(has(&text, "/Title <FEFF00E90063006800610070007400650072>"));
    assert!(has(&text, "/URI (https://example.com/caf%C3%A9)"));
}

#[test]
fn links_and_outlines_are_written() {
    let scene = multi_page(vec![
        (Vec::new(), bp(200.0), bp(100.0)),
        (Vec::new(), bp(200.0), bp(150.0)),
    ]);
    let options = prelum_pdf::WriteOptions {
        compress: false,
        version: prelum_pdf::PdfVersion::default(),
        metadata: prelum_pdf::Metadata {
            title: Some("A Title".to_string()),
            author: Some("An Author".to_string()),
            subject: Some("S".to_string()),
            keywords: Some("k1 k2".to_string()),
            creator: Some("Prelum Test".to_string()),
        },
        language: Some("en-US".to_string()),
        annotations: vec![
            prelum_pdf::LinkAnnotation {
                page: 1,
                rect: [bp(10.0), bp(20.0), bp(60.0), bp(50.0)],
                target: prelum_pdf::LinkTarget::Uri("https://example.com/a?b=1".to_string()),
                border: Some([0.0, 0.5, 0.0]),
            },
            prelum_pdf::LinkAnnotation {
                page: 1,
                rect: [bp(10.0), bp(60.0), bp(40.0), bp(80.0)],
                target: prelum_pdf::LinkTarget::Destination(
                    prelum_pdf::Destination::Position {
                        page: 2,
                        x: bp(30.0),
                        y: bp(40.0),
                    },
                ),
                border: None,
            },
            prelum_pdf::LinkAnnotation {
                page: 2,
                rect: [bp(10.0), bp(10.0), bp(40.0), bp(30.0)],
                target: prelum_pdf::LinkTarget::Destination(prelum_pdf::Destination::Page(1)),
                border: None,
            },
        ],
        outlines: vec![
            prelum_pdf::OutlineEntry {
                title: "Chapter 1".to_string(),
                destination: prelum_pdf::Destination::Page(1),
                children: vec![
                    prelum_pdf::OutlineEntry {
                        title: "Section 1".to_string(),
                        destination: prelum_pdf::Destination::Position {
                            page: 1,
                            x: bp(10.0),
                            y: bp(20.0),
                        },
                        children: Vec::new(),
                    },
                    prelum_pdf::OutlineEntry {
                        title: "Section 2".to_string(),
                        destination: prelum_pdf::Destination::Page(2),
                        children: Vec::new(),
                    },
                ],
            },
            prelum_pdf::OutlineEntry {
                title: "Chapter 2".to_string(),
                destination: prelum_pdf::Destination::Position {
                    page: 2,
                    x: bp(5.0),
                    y: bp(6.0),
                },
                children: Vec::new(),
            },
        ],
    };
    let pdf = write_options(&scene, &TestFonts, &options).expect("the scene writes");
    validate_pdf(&pdf);
    qpdf_check(&pdf, "links-outlines");
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/Title (A Title)"));
    assert!(has(&text, "/Author (An Author)"));
    assert!(has(&text, "/Subject (S)"));
    assert!(has(&text, "/Keywords (k1 k2)"));
    assert!(has(&text, "/Creator (Prelum Test)"));
    assert!(has(&text, "/Producer (Prelum 0.0.1)"));
    assert!(!text.contains("/CreationDate"));
    assert!(!text.contains("/ModDate"));
    assert!(has(&text, "/Lang (en-US)"));
    assert!(has(&text, "/Subtype /Link"));
    let flat = compact(&text);
    assert_eq!(flat.matches("/Subtype/Link").count(), 3);
    let height1 = sp_to_bp(bp(100.0));
    let height2 = sp_to_bp(bp(150.0));
    let rect = |x0: f64, y0: f64, x1: f64, y1: f64, height: f64| {
        format!(
            "/Rect [{} {} {} {}]",
            object_number(sp_to_bp(bp(x0))),
            object_number(height - sp_to_bp(bp(y1))),
            object_number(sp_to_bp(bp(x1))),
            object_number(height - sp_to_bp(bp(y0)))
        )
    };
    assert!(has(&text, &rect(10.0, 20.0, 60.0, 50.0, height1)));
    assert!(has(&text, &rect(10.0, 60.0, 40.0, 80.0, height1)));
    assert!(has(&text, &rect(10.0, 10.0, 40.0, 30.0, height2)));
    assert!(has(&text, "/Border [0 0.5 0]"));
    assert!(has(&text, "/Border [0 0 0]"));
    assert!(has(&text, "/A << /S /URI /URI (https://example.com/a?b=1) >>"));
    assert!(has(&text, "/Dest ["));
    assert!(has(
        &text,
        &format!(
            "/XYZ {} {} null",
            object_number(sp_to_bp(bp(30.0))),
            object_number(height2 - sp_to_bp(bp(40.0)))
        )
    ));
    assert!(has(&text, "/Fit]"));
    assert!(has(&text, "/Type /Outlines"));
    assert!(has(&text, "/Outlines "));
    assert!(has(&text, "/Count 4"));
    assert!(has(&text, "/Title (Chapter 1)"));
    assert!(has(&text, "/Title (Chapter 2)"));
    assert!(has(&text, "/Title (Section 1)"));
    assert!(has(&text, "/Title (Section 2)"));
    assert!(has(
        &text,
        &format!(
            "/XYZ {} {} null",
            object_number(sp_to_bp(bp(10.0))),
            object_number(height1 - sp_to_bp(bp(20.0)))
        )
    ));
    assert!(has(
        &text,
        &format!(
            "/XYZ {} {} null",
            object_number(sp_to_bp(bp(5.0))),
            object_number(height2 - sp_to_bp(bp(6.0)))
        )
    ));
    assert!(has(&text, "/Parent "));
    assert!(has(&text, "/Prev "));
    assert!(has(&text, "/Next "));
    assert!(has(&text, "/First "));
    assert!(has(&text, "/Last "));
    assert_eq!(flat.matches("/Subtype/Link").count(), 3);
    assert_eq!(flat.matches("/Annots[").count(), 2);

    let path = pdf_path("links-outlines");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdfinfo", &[path.to_str().unwrap()]) {
        assert!(
            output.status.success(),
            "pdfinfo failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let info = String::from_utf8_lossy(&output.stdout);
        assert!(info.contains("Title:") && info.contains("A Title"), "{info}");
        assert!(info.contains("Author:") && info.contains("An Author"), "{info}");
        assert!(info.contains("Pages:") && info.contains("2"), "{info}");
    }
    if let Some(output) = run_tool("mutool", &["show", path.to_str().unwrap(), "outline"]) {
        assert!(
            output.status.success(),
            "mutool show outline failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let outline = String::from_utf8_lossy(&output.stdout);
        assert!(outline.contains("Chapter 1"), "{outline}");
        assert!(outline.contains("Section 2"), "{outline}");
    }
    let _ = std::fs::remove_file(&path);
}

#[test]
fn invalid_annotation_and_outline_pages_are_errors() {
    let scene = rule_page();
    let mut options = prelum_pdf::WriteOptions::default();
    options.annotations.push(prelum_pdf::LinkAnnotation {
        page: 2,
        rect: [0, 0, PT, PT],
        target: prelum_pdf::LinkTarget::Uri("https://example.com".to_string()),
        border: None,
    });
    assert_eq!(
        write_options(&scene, &TestFonts, &options),
        Err(Error::InvalidPage { page: 2, pages: 1 })
    );
    let mut options = prelum_pdf::WriteOptions::default();
    options.outlines.push(prelum_pdf::OutlineEntry {
        title: "Nowhere".to_string(),
        destination: prelum_pdf::Destination::Page(0),
        children: Vec::new(),
    });
    assert_eq!(
        write_options(&scene, &TestFonts, &options),
        Err(Error::InvalidPage { page: 0, pages: 1 })
    );
    let mut options = prelum_pdf::WriteOptions::default();
    options.annotations.push(prelum_pdf::LinkAnnotation {
        page: 1,
        rect: [0, 0, PT, PT],
        target: prelum_pdf::LinkTarget::Destination(prelum_pdf::Destination::Position {
            page: 3,
            x: 0,
            y: 0,
        }),
        border: None,
    });
    assert_eq!(
        write_options(&scene, &TestFonts, &options),
        Err(Error::InvalidPage { page: 3, pages: 1 })
    );
}

#[test]
fn compression_version_and_default_options_behave() {
    let library = synthetic_library();
    let mut scene = Scene::default();
    scene.add_font(font(b"testfont", 10 * PT));
    for index in 0..64 {
        scene.push(Op::Rect {
            x: index * PT,
            y: PT,
            width: PT,
            height: PT / 2,
            colour: Colour::Gray(0),
            turn: None,
            opacity: 1.0,
            span: SourceSpan::SYNTHETIC,
        });
    }
    scene.push(Op::Text {
        x: 2 * PT,
        y: 30 * PT,
        font: FontId(0),
        width: 11 * PT,
        glyphs: vec![placed(b'A', 5 * PT), placed(b'B', 6 * PT)],
        text: None,
        matrix: None,
        colour: Colour::Gray(0),
        opacity: 1.0,
        span: SourceSpan::SYNTHETIC,
    });
    scene.push(Op::PageBreak {
        width: 612 * PT,
        height: 792 * PT,
        span: SourceSpan::SYNTHETIC,
    });

    let (plain, _) = write_with(&scene, &library);
    let explicit = write_options(
        &scene,
        &library,
        &prelum_pdf::WriteOptions::default(),
    )
    .expect("the default options write");
    assert_eq!(plain, explicit, "default options match write()");

    let options = prelum_pdf::WriteOptions {
        compress: true,
        version: prelum_pdf::PdfVersion { major: 1, minor: 4 },
        ..prelum_pdf::WriteOptions::default()
    };
    let compressed = write_options(&scene, &library, &options).expect("the compressed scene writes");
    let again = write_options(&scene, &library, &options).expect("the compressed scene writes again");
    assert_eq!(compressed, again, "compression is deterministic");
    assert_ne!(compressed, plain, "compressed streams differ from raw ones");
    validate_pdf_version(&compressed, b"%PDF-1.4\n");
    qpdf_check(&compressed, "compressed");
    let text = String::from_utf8_lossy(&compressed);
    assert!(has(&text, "/Filter /FlateDecode"));

    let document = torcular_syntax::lopdf::Document::load_mem(&compressed)
        .expect("the compressed PDF parses");
    let (plain_clear, plain_binary) = font_stream_parts(&plain);
    let mut expected_font = plain_clear;
    expected_font.extend_from_slice(&plain_binary);
    let mut saw_font = false;
    let mut saw_content = false;
    let mut compressed_streams = 0usize;
    for object in document.objects.values() {
        let torcular_syntax::Object::Stream(stream) = object else {
            continue;
        };
        if stream.dict.get(b"Filter").is_ok() {
            compressed_streams += 1;
            let plain_stream = stream
                .decompressed_content()
                .expect("the FlateDecode stream decodes");
            if stream.dict.get(b"Length1").is_ok() {
                saw_font = true;
                assert_eq!(plain_stream, expected_font);
            } else if contains(&plain_stream, b" TJ\n") {
                saw_content = true;
            }
        }
    }
    assert!(saw_font, "the font stream is compressed");
    assert!(saw_content, "the content stream is compressed");
    assert!(compressed_streams >= 2, "at least the font and content streams");

    let path = pdf_path("compressed");
    std::fs::write(&path, &compressed).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed on the compressed PDF: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "AB", "pdftotext reads the compressed embedded font");
    }
    let _ = std::fs::remove_file(&path);

    let rule = rule_page();
    for version in [
        prelum_pdf::PdfVersion { major: 0, minor: 0 },
        prelum_pdf::PdfVersion { major: 1, minor: 9 },
        prelum_pdf::PdfVersion { major: 3, minor: 0 },
    ] {
        let options = prelum_pdf::WriteOptions {
            version,
            ..prelum_pdf::WriteOptions::default()
        };
        assert_eq!(
            write_options(&rule, &TestFonts, &options),
            Err(Error::InvalidVersion)
        );
    }
    let modern = prelum_pdf::WriteOptions {
        version: prelum_pdf::PdfVersion { major: 2, minor: 0 },
        ..prelum_pdf::WriteOptions::default()
    };
    let pdf = write_options(&rule, &TestFonts, &modern).expect("PDF 2.0 is valid");
    validate_pdf_version(&pdf, b"%PDF-2.0\n");
}

fn page_source_pdf(
    pages_attributes: &str,
    page_attributes: &str,
    content: &str,
    extra_objects: &[&str],
) -> Vec<u8> {
    page_source_pdf_with_media(
        "[0 0 100 50]",
        pages_attributes,
        page_attributes,
        content,
        extra_objects,
    )
}

fn page_source_pdf_with_media(
    media_box: &str,
    pages_attributes: &str,
    page_attributes: &str,
    content: &str,
    extra_objects: &[&str],
) -> Vec<u8> {
    let stream = format!(
        "<< /Length {} >>\nstream\n{}\nendstream",
        content.len(),
        content
    );
    let pages = format!("<< /Type /Pages /Kids [3 0 R] /Count 1 {pages_attributes} >>");
    let page = format!(
        "<< /Type /Page /Parent 2 0 R /MediaBox {media_box} /Contents 4 0 R /Resources << >> {page_attributes} >>"
    );
    let mut objects: Vec<String> = vec![
        "<< /Type /Catalog /Pages 2 0 R >>".to_string(),
        pages,
        page,
        stream,
    ];
    objects.extend(extra_objects.iter().map(|value| (*value).to_string()));
    let refs: Vec<&str> = objects.iter().map(String::as_str).collect();
    tiny_pdf(&refs, false)
}

fn included_pdf_scene(source: Vec<u8>, width: f64, height: f64) -> Scene {
    one_page(
        vec![Op::Image {
            origin: Point {
                x: bp(50.0),
                y: bp(50.0),
            },
            u: Point {
                x: bp(width),
                y: 0,
            },
            v: Point {
                x: 0,
                y: bp(height),
            },
            data: Arc::from(source),
            mime: "application/pdf",
            interpolate: false,
            span: SourceSpan::SYNTHETIC,
        }],
        bp(320.0),
        bp(320.0),
    )
}

fn included_form_geometry(pdf: &[u8]) -> ([f32; 4], [f32; 6]) {
    let document = torcular_syntax::lopdf::Document::load_mem(pdf).expect("destination PDF parses");
    for object in document.objects.values() {
        let torcular_syntax::Object::Stream(stream) = object else {
            continue;
        };
        if stream
            .dict
            .get(b"Subtype")
            .and_then(|value| value.as_name())
            .ok()
            != Some(b"Form".as_slice())
        {
            continue;
        }
        let bbox = stream
            .dict
            .get(b"BBox")
            .expect("form BBox")
            .as_array()
            .expect("BBox array");
        let matrix = stream
            .dict
            .get(b"Matrix")
            .expect("form Matrix")
            .as_array()
            .expect("Matrix array");
        let mut bbox_values = [0.0_f32; 4];
        for (slot, value) in bbox_values.iter_mut().zip(bbox) {
            *slot = value.as_float().expect("BBox number");
        }
        let mut matrix_values = [0.0_f32; 6];
        for (slot, value) in matrix_values.iter_mut().zip(matrix) {
            *slot = value.as_float().expect("Matrix number");
        }
        return (bbox_values, matrix_values);
    }
    panic!("the destination PDF has a Form XObject");
}

fn ppm_token(data: &[u8], pos: &mut usize) -> String {
    loop {
        while matches!(data.get(*pos), Some(byte) if byte.is_ascii_whitespace()) {
            *pos += 1;
        }
        if data.get(*pos) == Some(&b'#') {
            while let Some(&byte) = data.get(*pos) {
                *pos += 1;
                if byte == b'\n' {
                    break;
                }
            }
            continue;
        }
        break;
    }
    let start = *pos;
    while let Some(&byte) = data.get(*pos) {
        if byte.is_ascii_whitespace() || byte == b'#' {
            break;
        }
        *pos += 1;
    }
    String::from_utf8_lossy(&data[start..*pos]).into_owned()
}

type InkBBox = Option<(usize, usize, usize, usize)>;
type RenderedInk = (usize, usize, InkBBox);

fn ppm_ink_bbox(path: &std::path::Path) -> RenderedInk {
    let data = std::fs::read(path).expect("pdftoppm wrote a PPM");
    let mut pos = 0usize;
    assert_eq!(ppm_token(&data, &mut pos), "P6");
    let width: usize = ppm_token(&data, &mut pos)
        .parse()
        .expect("PPM width");
    let height: usize = ppm_token(&data, &mut pos)
        .parse()
        .expect("PPM height");
    assert_eq!(ppm_token(&data, &mut pos), "255");
    if data.get(pos) == Some(&b'\r') && data.get(pos + 1) == Some(&b'\n') {
        pos += 2;
    } else if matches!(data.get(pos), Some(byte) if byte.is_ascii_whitespace()) {
        pos += 1;
    }
    let pixels = &data[pos..];
    assert_eq!(pixels.len(), width * height * 3, "PPM sample count");
    let mut bbox: Option<(usize, usize, usize, usize)> = None;
    for y in 0..height {
        for x in 0..width {
            let at = (y * width + x) * 3;
            if pixels[at] < 128 && pixels[at + 1] < 128 && pixels[at + 2] < 128 {
                bbox = Some(match bbox {
                    None => (x, y, x, y),
                    Some((x0, y0, x1, y1)) => (x0.min(x), y0.min(y), x1.max(x), y1.max(y)),
                });
            }
        }
    }
    (width, height, bbox)
}

fn render_pdf_ink_bbox(pdf: &[u8], name: &str) -> Option<RenderedInk> {
    let pdf_path = std::env::temp_dir().join(format!(
        "prelum-pdf-{}-{name}.pdf",
        std::process::id()
    ));
    std::fs::write(&pdf_path, pdf).expect("the destination PDF is written");
    let prefix = std::env::temp_dir().join(format!(
        "prelum-pdf-{}-{name}-ppm",
        std::process::id()
    ));
    let Some(output) = run_tool(
        "pdftoppm",
        &[
            "-r",
            "72",
            "-singlefile",
            pdf_path.to_str().expect("PDF path"),
            prefix.to_str().expect("PPM prefix"),
        ],
    ) else {
        let _ = std::fs::remove_file(&pdf_path);
        return None;
    };
    let ppm_path = prefix.with_extension("ppm");
    if !output.status.success() {
        let _ = std::fs::remove_file(&pdf_path);
        panic!(
            "pdftoppm failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
    }
    let result = ppm_ink_bbox(&ppm_path);
    let _ = std::fs::remove_file(&ppm_path);
    let _ = std::fs::remove_file(&pdf_path);
    Some(result)
}

#[test]
fn pdf_inclusion_applies_page_rotation_and_user_unit() {
    let content = "0 g 0 0 20 10 re f";
    for unit in [1.0_f64, 2.0] {
        let unit_attribute = if unit == 1.0 {
            String::new()
        } else {
            format!(" /UserUnit {unit}")
        };
        for rotate in [0_usize, 90, 180, 270] {
            let page_attributes = format!("/Rotate {rotate}{unit_attribute}");
            let source = page_source_pdf("", &page_attributes, content, &[]);
            let (display_width, display_height) = match rotate {
                90 | 270 => (50.0 * unit, 100.0 * unit),
                _ => (100.0 * unit, 50.0 * unit),
            };
            let scene = included_pdf_scene(source, display_width, display_height);
            let (pdf, report) = write(&scene);
            assert_eq!(report.images, 1);
            let (again, _) = write(&scene);
            assert_eq!(
                pdf, again,
                "rotate {rotate} unit {unit} inclusion is deterministic"
            );

            let (bbox, matrix) = included_form_geometry(&pdf);
            let expected_bbox = [0.0_f32, 0.0, (100.0 * unit) as f32, (50.0 * unit) as f32];
            for (actual, expected) in bbox.iter().zip(expected_bbox) {
                assert!(
                    (actual - expected).abs() < 1e-4,
                    "bbox {bbox:?} differs at rotate {rotate} unit {unit}"
                );
            }
            let width = 100.0 * unit;
            let height = 50.0 * unit;
            let expected_matrix = match rotate {
                0 => [1.0 / width, 0.0, 0.0, 1.0 / height, 0.0, 0.0],
                90 => [0.0, -1.0 / width, 1.0 / height, 0.0, 0.0, 1.0],
                180 => [-1.0 / width, 0.0, 0.0, -1.0 / height, 1.0, 1.0],
                _ => [0.0, 1.0 / width, -1.0 / height, 0.0, 1.0, 0.0],
            };
            for (actual, expected) in matrix.iter().zip(expected_matrix) {
                assert!(
                    ((*actual as f64) - expected).abs() < 1e-5,
                    "matrix {matrix:?} differs at rotate {rotate} unit {unit}"
                );
            }

            let (ink_x0, ink_y0, ink_x1, ink_y1) = match rotate {
                0 => (0.0, 40.0 * unit, 20.0 * unit, 50.0 * unit),
                90 => (0.0, 0.0, 10.0 * unit, 20.0 * unit),
                180 => (80.0 * unit, 0.0, 100.0 * unit, 10.0 * unit),
                _ => (40.0 * unit, 80.0 * unit, 50.0 * unit, 100.0 * unit),
            };
            let name = format!("rotate-{rotate}-unit-{}", unit as i32);
            if let Some((rendered_width, rendered_height, bbox)) =
                render_pdf_ink_bbox(&pdf, &name)
            {
                assert!(
                    (rendered_width as f64 - 320.0).abs() <= 1.0
                        && (rendered_height as f64 - 320.0).abs() <= 1.0,
                    "rendered page is {rendered_width}x{rendered_height}"
                );
                let (x0, y0, x1, y1) = bbox.expect("the included page draws ink");
                let expected = (
                    50.0 + ink_x0,
                    50.0 + ink_y0,
                    50.0 + ink_x1 - 1.0,
                    50.0 + ink_y1 - 1.0,
                );
                assert!(
                    (x0 as f64 - expected.0).abs() <= 2.0
                        && (y0 as f64 - expected.1).abs() <= 2.0
                        && (x1 as f64 - expected.2).abs() <= 2.0
                        && (y1 as f64 - expected.3).abs() <= 2.0,
                    "ink bbox {bbox:?} != expected {expected:?} at rotate {rotate} unit {unit}"
                );
            }
        }
    }
}

#[test]
fn pdf_inclusion_rotation_and_user_unit_are_inherited_and_validated() {
    let content = "0 g 0 0 20 10 re f";

    let baseline_source = page_source_pdf("", "", content, &[]);
    let baseline_scene = included_pdf_scene(baseline_source, 100.0, 50.0);
    let (baseline, _) = write(&baseline_scene);

    let direct_source = page_source_pdf("", "/Rotate 90 /UserUnit 2", content, &[]);
    let direct_scene = included_pdf_scene(direct_source, 100.0, 200.0);
    let (direct, _) = write(&direct_scene);
    let inherited_source = page_source_pdf("/Rotate 90 /UserUnit 2", "", content, &[]);
    let inherited_scene = included_pdf_scene(inherited_source, 100.0, 200.0);
    let (inherited, _) = write(&inherited_scene);
    assert_eq!(inherited, direct, "inherited attributes match page attributes");
    let indirect_source = page_source_pdf("/Rotate 5 0 R /UserUnit 6 0 R", "", content, &["90", "2"]);
    let indirect_scene = included_pdf_scene(indirect_source, 100.0, 200.0);
    let (indirect, _) = write(&indirect_scene);
    assert_eq!(indirect, direct, "indirect attributes are dereferenced");

    for (from, to) in [("450", "90"), ("-90", "270"), ("-450", "270")] {
        let from_source = page_source_pdf("", &format!("/Rotate {from}"), content, &[]);
        let to_source = page_source_pdf("", &format!("/Rotate {to}"), content, &[]);
        let from_scene = included_pdf_scene(from_source, 100.0, 50.0);
        let to_scene = included_pdf_scene(to_source, 100.0, 50.0);
        let (from_pdf, _) = write(&from_scene);
        let (to_pdf, _) = write(&to_scene);
        assert_eq!(from_pdf, to_pdf, "/Rotate {from} normalizes like {to}");
    }

    for attributes in [
        "/Rotate 45",
        "/Rotate 90.5",
        "/Rotate /Sideways",
        "/Rotate (90)",
        "/UserUnit 0",
        "/UserUnit -2",
        "/UserUnit /Bad",
        "/UserUnit 100000000",
        "/UserUnit 0.00000001",
    ] {
        let source = page_source_pdf("", attributes, content, &[]);
        let scene = included_pdf_scene(source, 100.0, 50.0);
        let (pdf, report) = write(&scene);
        assert_eq!(report.images, 1);
        let (again, _) = write(&scene);
        assert_eq!(pdf, again, "{attributes} is deterministic");
        assert_eq!(
            pdf, baseline,
            "malformed {attributes} falls back to the unrotated unit form"
        );
    }
    let bad_reference_source = page_source_pdf("", "/Rotate 5 0 R", content, &["/Sideways"]);
    let bad_reference_scene = included_pdf_scene(bad_reference_source, 100.0, 50.0);
    let (bad_reference, _) = write(&bad_reference_scene);
    assert_eq!(
        bad_reference, baseline,
        "a non-numeric indirect /Rotate is ignored"
    );
}

#[test]
fn pdf_inclusion_rotates_and_scales_a_shifted_page_box() {
    let source = page_source_pdf_with_media(
        "[10 20 110 70]",
        "",
        "/Rotate 90 /UserUnit 2",
        "0 g 10 20 20 10 re f",
        &[],
    );
    let scene = included_pdf_scene(source, 100.0, 200.0);
    let (pdf, report) = write(&scene);
    assert_eq!(report.images, 1);
    let (again, _) = write(&scene);
    assert_eq!(pdf, again, "shifted-box inclusion is deterministic");
    let (bbox, matrix) = included_form_geometry(&pdf);
    for (actual, expected) in bbox.iter().zip([20.0_f32, 40.0, 220.0, 140.0]) {
        assert!((actual - expected).abs() < 1e-4, "bbox {bbox:?}");
    }
    for (actual, expected) in matrix
        .iter()
        .zip([0.0_f32, -0.005, 0.01, 0.0, -0.4, 1.1])
    {
        assert!((actual - expected).abs() < 1e-5, "matrix {matrix:?}");
    }
    if let Some((_, _, bbox)) = render_pdf_ink_bbox(&pdf, "shifted-box") {
        let (x0, y0, x1, y1) = bbox.expect("the included page draws ink");
        let expected = (50.0, 50.0, 69.0, 89.0);
        assert!(
            (x0 as f64 - expected.0).abs() <= 2.0
                && (y0 as f64 - expected.1).abs() <= 2.0
                && (x1 as f64 - expected.2).abs() <= 2.0
                && (y1 as f64 - expected.3).abs() <= 2.0,
            "ink bbox {bbox:?} != expected {expected:?}"
        );
    }
}

#[test]
fn raw_backend_objects_keep_empty_newline_and_binary_stream_semantics() {
    let scene = rule_page();
    let objects = vec![
        prelum_pdf::PdfObject {
            number: 1,
            stream: false,
            attr: Vec::new(),
            data: Vec::new(),
        },
        prelum_pdf::PdfObject {
            number: 2,
            stream: false,
            attr: Vec::new(),
            data: b"NOEOL-MARKER\n".to_vec(),
        },
        prelum_pdf::PdfObject {
            number: 3,
            stream: false,
            attr: Vec::new(),
            data: b"WITHEOL-MARKER\n".to_vec(),
        },
        prelum_pdf::PdfObject {
            number: 4,
            stream: true,
            attr: Vec::new(),
            data: (0..=255u8).collect(),
        },
    ];
    let options = prelum_pdf::WriteOptions {
        compress: false,
        ..prelum_pdf::WriteOptions::default()
    };
    let mut first = Vec::new();
    let report = prelum_pdf::write_with_objects(
        &scene,
        &TestFonts,
        &options,
        &objects,
        &mut first,
    )
    .expect("the backend objects write");
    assert_eq!(report.images, 0);
    validate_pdf(&first);
    assert!(contains(&first, b" 0 obj\nendobj\n"));
    assert!(contains(&first, b"NOEOL-MARKER\nendobj\n"));
    assert!(contains(&first, b"WITHEOL-MARKER\nendobj\n"));
    let binary: Vec<u8> = (0..=255u8).collect();
    assert!(contains(&first, &binary));
    let mut second = Vec::new();
    prelum_pdf::write_with_objects(
        &scene,
        &TestFonts,
        &options,
        &objects,
        &mut second,
    )
    .expect("the backend objects write again");
    assert_eq!(first, second, "backend objects are deterministic");
}

#[test]
fn pdf_inclusion_page_marker_selects_the_requested_page() {
    let mut source = multi_page_text_source();
    source.extend_from_slice(b"\n%PRELUM-PAGE:2\n");
    let scene = pdf_image_scene(source, "application/pdf");
    let (pdf, report) = write(&scene);
    assert_eq!(report.images, 1);
    let text = String::from_utf8_lossy(&pdf);
    assert!(has(&text, "/BBox [0 0 100 100]"));
    assert!(!has(&text, "/BBox [0 0 50 50]"));
    let path = pdf_path("pdf-selected-page");
    std::fs::write(&path, &pdf).expect("the PDF is written");
    if let Some(output) = run_tool("pdftotext", &[path.to_str().unwrap(), "-"]) {
        assert!(
            output.status.success(),
            "pdftotext failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let extracted = String::from_utf8_lossy(&output.stdout);
        let words: String = extracted.split_whitespace().collect();
        assert_eq!(words, "B", "page 2 is included");
    }
    let _ = std::fs::remove_file(&path);

    let mut missing = multi_page_text_source();
    missing.extend_from_slice(b"\n%PRELUM-PAGE:5\n");
    let scene = pdf_image_scene(missing, "application/pdf");
    let mut out = Vec::new();
    assert_eq!(
        prelum_pdf::write(&scene, &TestFonts, &mut out),
        Err(Error::InvalidImage)
    );
}
