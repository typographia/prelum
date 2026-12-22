use crate::Error;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum ColorSpace {
    Gray,
    Rgb,
    Cmyk,
}

impl ColorSpace {
    pub(crate) fn name(self) -> &'static str {
        match self {
            ColorSpace::Gray => "DeviceGray",
            ColorSpace::Rgb => "DeviceRGB",
            ColorSpace::Cmyk => "DeviceCMYK",
        }
    }
}

#[derive(Debug)]
pub(crate) enum ImageData {
    Jpeg {
        width: u32,
        height: u32,
        color: ColorSpace,
        inverted_cmyk: bool,
        data: Vec<u8>,
    },
    Raw {
        width: u32,
        height: u32,
        color: ColorSpace,
        pixels: Vec<u8>,
        alpha: Option<Vec<u8>>,
    },
}

pub(crate) fn is_pdf(mime: &str, data: &[u8]) -> bool {
    crate::pdf_image::is_pdf(mime, data)
}

pub(crate) fn decode(mime: &'static str, data: &[u8]) -> Result<ImageData, Error> {
    match mime {
        "image/jpeg" | "image/jpg" | "image/pjpeg" => decode_jpeg(data),
        "image/png" => decode_png(data),
        other => {
            if data.starts_with(&[0xFF, 0xD8]) {
                decode_jpeg(data)
            } else if data.starts_with(b"\x89PNG\r\n\x1a\n") {
                decode_png(data)
            } else {
                Err(Error::UnsupportedImage { mime: other })
            }
        }
    }
}

fn decode_jpeg(data: &[u8]) -> Result<ImageData, Error> {
    let info = jpeg_info(data)?;
    let color = match info.components {
        1 => ColorSpace::Gray,
        3 => ColorSpace::Rgb,
        4 => ColorSpace::Cmyk,
        _ => return Err(Error::InvalidImage),
    };
    Ok(ImageData::Jpeg {
        width: info.width,
        height: info.height,
        color,
        inverted_cmyk: info.components == 4 && info.adobe,
        data: data.to_vec(),
    })
}

struct JpegInfo {
    width: u32,
    height: u32,
    components: u8,
    adobe: bool,
}

fn jpeg_info(data: &[u8]) -> Result<JpegInfo, Error> {
    if data.len() < 4 || data[0] != 0xFF || data[1] != 0xD8 {
        return Err(Error::InvalidImage);
    }
    let mut at = 2;
    let mut adobe = false;
    let mut found = None;
    while at < data.len() {
        if data[at] != 0xFF {
            return Err(Error::InvalidImage);
        }
        while at < data.len() && data[at] == 0xFF {
            at += 1;
        }
        if at >= data.len() {
            break;
        }
        let marker = data[at];
        at += 1;
        if marker == 0xD9 {
            break;
        }
        if marker == 0x01 || (0xD0..=0xD7).contains(&marker) {
            continue;
        }
        if at + 2 > data.len() {
            return Err(Error::InvalidImage);
        }
        let length = usize::from(u16::from_be_bytes([data[at], data[at + 1]]));
        if length < 2 || at + length > data.len() {
            return Err(Error::InvalidImage);
        }
        let body = &data[at + 2..at + length];
        match marker {
            0xC0 | 0xC1 | 0xC2 | 0xC3 | 0xC5 | 0xC6 | 0xC7 | 0xC9 | 0xCA | 0xCB | 0xCD | 0xCE
            | 0xCF => {
                if body.len() < 6 {
                    return Err(Error::InvalidImage);
                }
                let precision = body[0];
                let height = u32::from(u16::from_be_bytes([body[1], body[2]]));
                let width = u32::from(u16::from_be_bytes([body[3], body[4]]));
                let components = body[5];
                if precision != 8
                    || width == 0
                    || height == 0
                    || !matches!(components, 1 | 3 | 4)
                {
                    return Err(Error::InvalidImage);
                }
                if found.is_none() {
                    found = Some((width, height, components));
                }
            }
            0xEE => {
                if body.starts_with(b"Adobe") {
                    adobe = true;
                }
            }
            0xDA => break,
            _ => {}
        }
        at += length;
    }
    let (width, height, components) = found.ok_or(Error::InvalidImage)?;
    Ok(JpegInfo {
        width,
        height,
        components,
        adobe,
    })
}

fn decode_png(data: &[u8]) -> Result<ImageData, Error> {
    let decoded =
        ::image::load_from_memory_with_format(data, ::image::ImageFormat::Png)
            .map_err(|_| Error::InvalidImage)?;
    let width = decoded.width();
    let height = decoded.height();
    let color = decoded.color();
    let has_alpha = color.has_alpha();
    let has_color = color.has_color();
    match (has_color, has_alpha) {
        (false, false) => {
            let buffer = match decoded {
                ::image::DynamicImage::ImageLuma8(buffer) => buffer,
                other => other.to_luma8(),
            };
            let pixels = buffer.into_raw();
            check_len(pixels.len(), width, height, 1)?;
            Ok(ImageData::Raw {
                width,
                height,
                color: ColorSpace::Gray,
                pixels,
                alpha: None,
            })
        }
        (true, false) => {
            let buffer = match decoded {
                ::image::DynamicImage::ImageRgb8(buffer) => buffer,
                other => other.to_rgb8(),
            };
            let pixels = buffer.into_raw();
            check_len(pixels.len(), width, height, 3)?;
            Ok(ImageData::Raw {
                width,
                height,
                color: ColorSpace::Rgb,
                pixels,
                alpha: None,
            })
        }
        (false, true) => {
            let buffer = match decoded {
                ::image::DynamicImage::ImageLumaA8(buffer) => buffer,
                other => other.to_luma_alpha8(),
            };
            let raw = buffer.into_raw();
            check_len(raw.len(), width, height, 2)?;
            let mut gray = Vec::with_capacity(raw.len() / 2);
            let mut alpha = Vec::with_capacity(raw.len() / 2);
            for pair in raw.chunks_exact(2) {
                gray.push(pair[0]);
                alpha.push(pair[1]);
            }
            Ok(ImageData::Raw {
                width,
                height,
                color: ColorSpace::Gray,
                pixels: gray,
                alpha: Some(alpha),
            })
        }
        (true, true) => {
            let buffer = match decoded {
                ::image::DynamicImage::ImageRgba8(buffer) => buffer,
                other => other.to_rgba8(),
            };
            let raw = buffer.into_raw();
            check_len(raw.len(), width, height, 4)?;
            let mut rgb = Vec::with_capacity(raw.len() / 4 * 3);
            let mut alpha = Vec::with_capacity(raw.len() / 4);
            for quad in raw.chunks_exact(4) {
                rgb.extend_from_slice(&quad[..3]);
                alpha.push(quad[3]);
            }
            Ok(ImageData::Raw {
                width,
                height,
                color: ColorSpace::Rgb,
                pixels: rgb,
                alpha: Some(alpha),
            })
        }
    }
}

fn check_len(length: usize, width: u32, height: u32, channels: u64) -> Result<(), Error> {
    let expected = u64::from(width)
        .checked_mul(u64::from(height))
        .and_then(|pixels| pixels.checked_mul(channels))
        .and_then(|bytes| usize::try_from(bytes).ok());
    if expected == Some(length) {
        Ok(())
    } else {
        Err(Error::InvalidImage)
    }
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn jpeg_headers_are_read() {
        let data = include_bytes!("../tests/fixtures/rgb.jpg");
        let image = decode("image/jpeg", data).expect("a JPEG");
        match image {
            ImageData::Jpeg {
                width,
                height,
                color,
                ..
            } => {
                assert_eq!((width, height, color), (2, 2, ColorSpace::Rgb));
            }
            other => panic!("expected JPEG, got {other:?}"),
        }
    }

    #[test]
    fn png_pixels_and_alpha_are_separated() {
        let data = include_bytes!("../tests/fixtures/rgba.png");
        let image = decode("image/png", data).expect("a PNG");
        match image {
            ImageData::Raw {
                width,
                height,
                color,
                pixels,
                alpha,
            } => {
                assert_eq!((width, height, color), (2, 2, ColorSpace::Rgb));
                assert_eq!(pixels.len(), 12);
                assert_eq!(alpha.map(|a| a.len()), Some(4));
            }
            other => panic!("expected raw image, got {other:?}"),
        }
    }

    #[test]
    fn unsupported_bytes_are_reported() {
        assert!(matches!(
            decode("image/gif", b"GIF89a"),
            Err(Error::UnsupportedImage { mime: "image/gif" })
        ));
    }
}
