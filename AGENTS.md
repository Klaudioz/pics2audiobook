# Audiobook Generator - Technical Summary

## Overview
Python script converts book photos to audiobook using Gemini Vision OCR, Q&A generation, and TTS.

## Core Components

### API Key Management
- Class: `GeminiAPIRotator`
- Random key order at startup for initial distribution
- Round-robin rotation after each successful call
- Automatic rotation on rate limits/errors
- Tracks success/error per key
- Performance report: `Key #1: 22/22 (100%)`

### Main Pipeline
1. Load/prepare images (HEIC/JPEG/PNG/TIFF/BMP)
2. OCR extraction with Gemini Vision
3. Generate Q&A with age-appropriate questions
4. Text-to-speech with Gemini TTS
5. Concatenate to single MP3

## Key Features

### Smart OCR
- Explicit left-to-right, top-to-bottom reading order
- Ignores page numbers, headers, footers, footnotes
- EXIF orientation handling
- Per-page logging with char/word counts

### Text Cleaning for TTS
- Removes footnote markers (superscript numbers, bracketed refs)
- Strips multiple spaces
- Applied before audio generation

### Smart Chunking
- Splits at paragraph boundaries (preferred)
- Falls back to sentence boundaries
- Character limit as last resort (4000 chars)
- 200-char overlap for context continuity
- Prevents mid-sentence cuts and tone changes

### Dynamic Translations
- LLM generates UI translations for any language
- No hardcoded dictionaries
- Cached per session (1 API call)
- Fallback to English on failure
- Supports unlimited languages

### Q&A Generation
- Age-appropriate questions
- Difficulty levels: easy/medium/hard
- Translated labels per language
- Summary and comprehension questions

## Configuration (`config.py`)

```python
# Models
GEMINI_OCR_MODEL = "gemini-2.0-flash"
GEMINI_QA_MODEL = "gemini-2.0-flash"
GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"

# Audio
AUDIO_BITRATE = "128k"
AUDIO_SAMPLE_RATE = 24000
AUDIO_CHANNELS = 1

# Text Processing
TTS_CHUNK_SIZE = 4000
TTS_CHUNK_OVERLAP = 200
MAX_TEXT_LENGTH_FOR_QA = 15000

# API
MAX_RETRIES = 3
RETRY_BACKOFF_MAX = 5
RANDOMIZE_API_KEYS = True
AUTO_ROTATE_KEYS = True
```

## Output Files

1. `{output}.mp3` - Complete audiobook
2. `{output}_qa.txt` - Q&A with translated headers
3. `{output}_transcript.txt` - Plain text transcript
4. `logs/audiobook_YYYYMMDD_HHMMSS.log` - Detailed log

## Command Line

```bash
python generate_audiobook.py \
  --language LANG \
  --output FILE.mp3 \
  [--photos-dir DIR] \
  [--test-mode START-END] \
  [--voice VOICE_NAME] \
  [--num-questions N] \
  [--sort-order filename|modified|created]
```

## API Usage Tracking

Per-key metrics:
- Total calls
- Successful calls
- Failed calls
- Success rate percentage

Example output:
```
Key #1: 60/60 (100%)
Key #2: 4/4 (100%)
```

## Error Handling

### Rate Limits
- Exponential backoff (2s, 4s, 8s)
- Random key rotation
- Up to 3 retries per chunk
- Failed chunks logged

### OCR Issues
- Right-to-left reading corrected via explicit prompts
- Page map tracks which pages in which chunks
- Transcript always generated for debugging

### TTS Failures
- Chunk-level retry with key rotation
- Failed chunks reported in summary
- Audio still concatenated if partial success

## Recent Improvements

### Footnote Removal
Removes before TTS: ¹²³⁴⁵⁶⁷⁸⁹⁰ and [1], [2], etc.
Prevents "one", "two", "three" being spoken.

### Smart Chunking
Natural breaks prevent mid-sentence cuts.
Overlap maintains context between chunks.
Consistent tone throughout narration.

### Dynamic Translations
LLM generates labels on-demand.
70 lines of static translations removed.
Any language supported without code changes.

## Performance

- 46 pages: ~40 min processing
- Audio duration: ~75 min (11K words)
- API calls: ~64 total (OCR + QA + TTS)
- Log files: detailed per-page tracking

## Dependencies

- `google-genai` - Gemini API
- `pillow`, `pillow-heif` - Image processing
- `python-dotenv` - Config
- `tqdm` - Progress bars
- `ffmpeg` - Audio concatenation (external)

## Known Issues

### OCR Reading Order
Occasional right-to-left reading on complex layouts.
Mitigated by explicit prompt instructions.
Always review transcript before listening.

### Model Deprecation
Models change frequently.
All model names centralized in `config.py`.
Update when needed.

## Architecture Notes

- No `pydub` dependency (Python 3.13 compat)
- Direct `ffmpeg` subprocess calls
- Temp files cleaned automatically
- HEIC support via `pillow-heif`
- Caching: translations cached, keys randomized once
