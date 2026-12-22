//! Golden PDF bytes for a scene with turned rules, shadings, tiling, masks
//! and a transparency group.  Boxing `prelum_scene::Op` payloads is a layout
//! change only; the writer must emit exactly the same bytes.

use prelum_pdf::Fonts;
use prelum_scene::{
    Colour, Digest, Font, MaskShape, Op, Paint, Point, Scene, Segment, Shading, SourceSpan,
    TileShape, Tiling,
};
use prelum_type1::{Path, Segment as OutlineSegment};

const PT: i32 = 65_536;

struct TestFonts;

impl Fonts for TestFonts {
    fn outline(&self, _font: &Font, _code: u32) -> Option<Path> {
        Some(Path {
            segments: vec![
                OutlineSegment::MoveTo(0, 0),
                OutlineSegment::LineTo(PT, 0),
                OutlineSegment::LineTo(PT, PT),
                OutlineSegment::Close,
            ],
            width: PT,
        })
    }
}

fn path() -> Op {
    Op::Path {
        start: Point { x: 0, y: 0 },
        segments: vec![
            Segment::Line(Point { x: 10 * PT, y: 0 }),
            Segment::Line(Point { x: 10 * PT, y: 5 * PT }),
            Segment::Close,
        ],
        paint: Paint::Fill,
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

fn shaded() -> Op {
    let mut op = path();
    if let Op::Path {
        shading, tiling, ..
    } = &mut op
    {
        *shading = Some(Box::new(Shading::Radial {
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
        }));
        *tiling = None;
    }
    op
}

fn tiled() -> Op {
    let mut op = path();
    if let Op::Path {
        shading, tiling, ..
    } = &mut op
    {
        *shading = None;
        *tiling = Some(Box::new(Tiling {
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
        }));
    }
    op
}

fn masked() -> Op {
    Op::Mask {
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
            shading: Some(Box::new(Shading::Linear {
                from: Point { x: 0, y: 0 },
                to: Point { x: 10 * PT, y: 0 },
                stops: vec![(0.0, Colour::Gray(0)), (1.0, Colour::Gray(255))],
            })),
        }],
        ops: Vec::new(),
        matrix: [1.0, 0.0, 0.0, 1.0, 5.0, 6.0],
        span: SourceSpan::SYNTHETIC,
    }
}

#[test]
fn rich_scene_pdf_bytes_are_golden() {
    let mut scene = Scene::default();
    for op in [
        Op::Rect {
            x: 0,
            y: PT,
            width: 10 * PT,
            height: PT / 2,
            colour: Colour::Gray(0),
            turn: Some(Box::new([1.0, 0.0, 0.0, 1.0, 2.0, 3.0])),
            opacity: 0.5,
            span: SourceSpan::SYNTHETIC,
        },
        path(),
        shaded(),
        tiled(),
        masked(),
        Op::Group {
            opacity: 0.5,
            matrix: [1.0, 0.0, 0.0, 1.0, 2.0, 3.0],
            span: SourceSpan::SYNTHETIC,
        },
        path(),
        Op::EndGroup {
            span: SourceSpan::SYNTHETIC,
        },
    ] {
        scene.push(op);
    }
    scene.push(Op::PageBreak {
        width: 20 * PT,
        height: 20 * PT,
        span: SourceSpan::SYNTHETIC,
    });

    let mut pdf = Vec::new();
    prelum_pdf::write(&scene, &TestFonts, &mut pdf).expect("the rich scene writes");
    assert_eq!(pdf.len(), 2377, "PDF length changed");
    assert_eq!(
        Digest::of(&pdf).to_hex(),
        "25d71cd01305653c707fbc4989fbb9f25f3acf232d1c6d096275723a37bad52f",
        "PDF bytes changed after boxing"
    );
    let mut again = Vec::new();
    prelum_pdf::write(&scene, &TestFonts, &mut again).expect("the rich scene writes again");
    assert_eq!(pdf, again, "PDF output is deterministic");
}
