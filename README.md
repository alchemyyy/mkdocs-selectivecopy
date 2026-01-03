# MkDocs SelectiveCopy

A MkDocs plugin that only copies media files etc. that are actually referenced in your documentation, and automatically strips privacy-compromising metadata from images and videos.

## Features

- **Selective Copying** - Only copies media files that are linked in HTML output
- **Metadata Stripping** - Removes GPS coordinates, camera info, timestamps from images
- **Video Metadata Removal** - Strips metadata from video files using ffmpeg
- **Build Size Reduction** - Unused assets are not included in the final site

## Installation

```yaml
# mkdocs.yml
plugins:
  - selectivecopy
```

No configuration options required.

## Requirements

- **Pillow** + **piexif** - Required for image metadata stripping
- **ffmpeg** - Required for video metadata stripping (must be in PATH)

Install Python dependencies:
```bash
pip install Pillow piexif
```

---

## How It Works

### Processing Flow

```
┌─────────────────────────────────┐
│  on_files()                     │
│  Intercept all media files      │
│  Remove from MkDocs file list   │
│  Store in self.media_files      │
└─────────────────────────────────┘
          │
          ▼
    MkDocs builds HTML
    (without copying media)
          │
          ▼
┌─────────────────────────────────┐
│  on_post_build()                │
│  ┌───────────────────────────┐  │
│  │ Scan all HTML files       │  │
│  │ Extract src/href links    │  │
│  │ Parse JavaScript refs     │  │
│  └───────────────────────────┘  │
│  ┌───────────────────────────┐  │
│  │ For each referenced file: │  │
│  │ • Copy to site_dir        │  │
│  │ • Strip image metadata    │  │
│  │ • Strip video metadata    │  │
│  └───────────────────────────┘  │
└─────────────────────────────────┘
          │
          ▼
    Report statistics
```

### What Gets Scanned

The plugin scans HTML output for:

- `<img src="...">` tags
- `<video src="...">` tags
- `<a href="...">` links
- `<source src="...">` elements
- JavaScript string literals referencing media files

---

## Metadata Stripping

### Images

| Format | Method |
|--------|--------|
| `.jpg`, `.jpeg`, `.tiff`, `.tif` | EXIF selective stripping via piexif |
| `.png`, `.webp`, `.heic`, `.heif` | Full metadata removal via PIL |

**Preserved metadata:**
- Orientation (critical for display)
- Color space information
- Pixel dimensions
- Resolution (DPI)
- ICC color profile

**Removed metadata:**
- GPS coordinates
- Camera make/model
- Date/time taken
- Software used
- Thumbnails
- All other EXIF tags

### Videos

| Format | Method |
|--------|--------|
| `.mp4`, `.mkv`, `.avi`, `.mov`, `.webm`, `.m4v`, `.flv`, `.wmv` | ffmpeg metadata stripping |

Uses ffmpeg with `-map_metadata -1` to remove all metadata while preserving video/audio streams (no re-encoding).

---

## Examples

### Directory Structure

```
docs/
├── index.md           # Links to logo.png and intro.mp4
├── unused-draft.png   # Not referenced anywhere
├── logo.png           # Used in index.md
├── intro.mp4          # Used in index.md
└── archive/
    └── old-image.jpg  # Not referenced
```

### Build Output

```
site/
├── index.html
├── logo.png           # Copied (referenced)
└── intro.mp4          # Copied (referenced)
```

Files `unused-draft.png` and `archive/old-image.jpg` are NOT copied because they're not referenced.

---

## Console Output

```
INFO - SelectiveCopyPlugin initialized.
INFO - Intercepted 45 media files. Allowing 23 files to proceed.
INFO - Build complete. Scanning HTML files for required media...
INFO - Scan complete. Found 12 unique linked resources.
INFO - Copying required file: images/logo.png
INFO - Copying required file: videos/intro.mp4
INFO - --- Selective Copy Report ---
INFO - Total media files found:   45
INFO - Media files copied:        12
INFO - Image metadata stripped:   8
INFO - Video metadata stripped:   2
INFO - Total metadata stripped:   10
INFO - Media files skipped:       33
INFO - -------------------------------
```

---

## Privacy Benefits

This plugin helps protect privacy by automatically removing:

| Metadata Type | Risk |
|---------------|------|
| GPS coordinates | Location tracking |
| Date/time stamps | Activity patterns |
| Camera serial numbers | Device identification |
| Software versions | Security fingerprinting |
| Thumbnail images | May contain unedited content |

---

## Graceful Degradation

The plugin works even without optional dependencies:

| Missing Dependency | Behavior |
|--------------------|----------|
| Pillow/piexif | Image metadata stripping disabled, files still copied |
| ffmpeg | Video metadata stripping disabled, files still copied |

Warnings are logged when dependencies are missing.

---

## License

MIT
