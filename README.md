# Audiobook Generator from Photos (pics2audiobook)

Convert book photos into audiobooks with AI-powered OCR and text-to-speech, plus automatic Q&A generation.

## Features

- **Multi-format support**: HEIC, JPEG, PNG, TIFF, BMP
- **Auto-rotation**: Automatically handles image orientation
- **Smart ordering**: Sorts images by filename, modified date, or creation date
- **Gemini OCR**: Extracts text with left-to-right reading order, ignores page numbers, footnotes, images
- **Smart text cleaning**: Removes footnote markers (¹²³, [1]) before TTS
- **Natural chunking**: Splits at paragraph/sentence boundaries for smooth audio transitions
- **API key rotation**: Random distribution, automatic failover on rate limits, performance tracking
- **Dynamic translations**: AI-generated UI labels for unlimited language support
- **Content analysis**: Detects target age range
- **Q&A generation**: Creates comprehension questions with translated difficulty labels
- **Gemini TTS**: High-quality multilingual speech (30 voices)
- **Single MP3 output**: Complete audiobook in one file
- **Test mode**: Process specific page ranges for testing

## Prerequisites

- Python 3.8+
- ffmpeg (already installed on your system)
- Gemini API key(s) from [Google AI Studio](https://aistudio.google.com/apikey)

## Installation

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Copy `.env.example` to `.env` and add your API keys:
```bash
cp .env.example .env
```

3. Edit `.env` with your Gemini API keys:
```env
GEMINI_API_KEYS=your_key1,your_key2,your_key3
```

## Usage

```bash
python generate_audiobook.py --language en --output mybook.mp3
```

### Options

- `--language`: Language code or name (any language supported via AI)
- `--output`: Output MP3 file path
- `--photos-dir`: Directory containing photos (default: `photos`)
- `--test-mode START-END`: Process only specific pages (e.g., `3-5`)
- `--voice VOICE_NAME`: Override voice from .env (optional)
- `--num-questions N`: Number of Q&A questions to generate (default: 10)
- `--sort-order`: Image sorting method - `filename`, `modified`, or `created` (default: `filename`)

### Examples

**Full audiobook:**
```bash
python generate_audiobook.py --language en --output "harry_potter.mp3"
```

**Test mode (pages 3-5 only):**
```bash
python generate_audiobook.py --language en --output "test.mp3" --test-mode 3-5
```

**Custom voice:**
```bash
python generate_audiobook.py --language en --output "book.mp3" --voice Aoede
```

**Custom number of questions:**
```bash
python generate_audiobook.py --language en --output "book.mp3" --num-questions 20
```

**Sort by date created:**
```bash
python generate_audiobook.py --language en --output "book.mp3" --sort-order created
```

## Output Files

1. **`{output}.mp3`**: Complete audiobook
2. **`{output}_qa.txt`**: Readable Q&A file with:
   - Target age range
   - Book summary
   - Comprehension questions and answers (formatted for easy reading)
3. **`{output}_transcript.txt`**: Plain text transcript
   - Contains only the extracted text from all pages
   - No headers, page maps, or additional information
   - Ready for direct use or further processing
4. **`audiobook_YYYYMMDD_HHMMSS.log`**: Detailed execution log with timestamps

## Completion Summary

At the end of processing, the script displays:
- Pages processed
- Total word count
- Audio duration (HH:MM:SS)
- Processing time
- API key performance (calls per key with success rate)
- Output file locations

## Configuration

### Multiple Gemini API Keys & Auto-Retry

The script automatically rotates between multiple Gemini API keys when rate limits are hit:

```env
GEMINI_API_KEYS=key1,key2,key3,key4,key5
```

**Load distribution:**
- API keys are **randomized at startup** for initial distribution
- **Round-robin rotation** after each successful API call for even load balancing
- Prevents exhausting the first keys while others are unused
- Each key's usage is tracked with success/error metrics

**Retry behavior:**
- Each failed chunk is retried up to 3 times (or number of API keys, whichever is smaller)
- **Randomly rotates** to a different API key on errors (not sequential)
- Uses exponential backoff (2s, 4s, 8s) between retries
- Logs each retry attempt with detailed context

**Performance report:**
At the end of generation, you'll see a concise report of API key performance:

**Example output:**
```
================================================================================
GENERATION SUMMARY
================================================================================
Pages processed: 46
Total words: 11,085
Audio duration: 01:13:42
Processing time: 33:05
API calls: 64 total across 11 keys
Output file: libro.mp3
Q&A file: libro_qa.txt
Transcript: libro_transcript.txt
API key performance:
  Key #1: 22/22 (100%)
  Key #3: 18/18 (100%)
  Key #7: 24/25 (96%)
================================================================================
```

### Multilingual Support

**Dynamic Translation System:**
- The script uses AI to generate UI translations for ANY language
- No hardcoded dictionaries - supports unlimited languages
- Translations are cached per session (only 1 API call needed)
- Automatic fallback to English if translation fails

**Examples:**
```bash
# Japanese audiobook
python generate_audiobook.py --language ja --output book.mp3

# Arabic audiobook
python generate_audiobook.py --language ar --output book.mp3

# Korean audiobook
python generate_audiobook.py --language ko --output book.mp3
```

### Voice Selection

Gemini TTS offers 30 prebuilt voices. Configure them in `.env`:

```env
VOICE_EN=Puck      # Upbeat
VOICE_ES=Kore      # Firm
VOICE_FR=Aoede     # Breezy
VOICE_IT=Charon    # Informative
VOICE_JA=Puck      # Japanese
VOICE_AR=Kore      # Arabic
```

**Available voices:** Puck, Charon, Kore, Fenrir, Aoede, Zephyr, Orus, Leda, Callirrhoe, Autonoe, Enceladus, Iapetus, Umbriel, Algieba, Despina, Erinome, Algenib, Rasalgethi, Laomedeia, Achernar, Alnilam, Schedar, Gacrux, Pulcherrima, Achird, Zubenelgenubi, Vindemiatrix, Sadachbia, Sadaltager, Sulafat

Try voices in [AI Studio](https://aistudio.google.com/generate-speech) or see the [full list](https://ai.google.dev/gemini-api/docs/speech-generation#voices).

## How It Works

1. **Image Processing**: Loads images sorted by creation date, auto-rotates, converts HEIC to RGB
2. **OCR**: Extracts text using Gemini Vision API (intelligently ignores page numbers, footnotes, and images)
3. **Analysis**: Determines age range and generates summary
4. **Q&A Generation**: Creates comprehension questions matched to audience
5. **TTS**: Converts text to speech using Gemini 2.5 Flash TTS
6. **Concatenation**: Combines audio chunks into single MP3

## Troubleshooting

### Rate Limits

Add multiple Gemini API keys in `.env` for automatic rotation:
```env
GEMINI_API_KEYS=key1,key2,key3
```

### HEIC Support Issues

If HEIC images fail to load:
```bash
pip install --upgrade pillow-heif
```

### Audio Quality

Adjust bitrate in `generate_audiobook.py` (around line 329):
```python
'-b:a', '192k',  # Higher quality (default is 128k)
```

### Test Mode

Use `--test-mode` to process only a few pages before running the full book:

```bash
# Test with pages 1-3
python generate_audiobook.py --language en --output test.mp3 --test-mode 1-3
```

The script validates that the page range exists and provides clear error messages.

### Logging

Every run creates a detailed log file with timestamp:
- **Filename**: `audiobook_YYYYMMDD_HHMMSS.log`
- **Location**: `logs/` directory (auto-created)

**Log contents:**
- Every page processed with filename and stats (chars, words)
- Each TTS chunk with page mapping (e.g., "chunk 5 covers pages 12-15")
- All API calls and responses
- Errors with full context
- Performance metrics

**Finding audio issues:**
If audio doesn't match expected pages, check the log for:
```
TTS chunk 5/17: chars 16000-20000, pages: 12(IMG_4850.HEIC), 13(IMG_4851.HEIC), 14(IMG_4852.HEIC)
```

This tells you exactly which image files are in each audio segment.

## Configuration

### config.py

All model names and settings are centralized in `config.py` for easy updates:

```python
# Gemini Models (update these if models are deprecated)
GEMINI_OCR_MODEL = "gemini-2.0-flash"
GEMINI_QA_MODEL = "gemini-2.0-flash"
GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"

# Audio Settings
AUDIO_BITRATE = "128k"  # Adjust for quality
AUDIO_SAMPLE_RATE = 24000
```

When models are deprecated, simply update the model names in `config.py`.

### Image Sorting

Control the order images are processed:
- **`filename`** (default): Alphabetical by filename
- **`modified`**: By last modification date
- **`created`**: By creation date

```bash
python generate_audiobook.py --language en --output "book.mp3" --sort-order created
```

## Audio Quality Features

### Smart Text Chunking
Splits text at natural boundaries for seamless audio:
- **Paragraph breaks** (preferred): Splits at `\n\n`
- **Sentence breaks** (fallback): Splits at `. `, `! `, `? `
- **Character limit** (last resort): Maximum 4000 characters per chunk
- **Overlap**: 200 characters between chunks for context continuity

**Benefits:**
- No mid-sentence cuts
- Consistent voice tone across chunks
- Natural pauses at proper boundaries
- Smooth transitions throughout

### Footnote Marker Removal
Automatically removes TTS-unfriendly content:
- Superscript numbers: ¹²³⁴⁵⁶⁷⁸⁹⁰
- Bracketed references: [1], [2], etc.
- Multiple spaces

**Result:** Clean narration without "one", "two", "three" being spoken for footnotes.

## Known Issues & Solutions

### OCR Reading Order

**Issue:** Gemini Vision API may occasionally read text in wrong order (right-to-left instead of left-to-right), especially on pages with complex layouts.

**Solution:** The script includes explicit reading order instructions in the OCR prompt:
- "Read text from LEFT TO RIGHT, TOP TO BOTTOM"
- "Never start with the right side and then go back to the left side"

**If you encounter scrambled text:**
1. Check the transcript file (`*_transcript.txt`) to identify problematic pages
2. Look for text that seems out of order or doesn't flow naturally
3. Re-run the generation - the enhanced prompts should fix most issues
4. For persistent issues, you may need to:
   - Improve image quality (better lighting, focus)
   - Crop or rotate the image to standard book page orientation
   - Process problematic pages separately with `--test-mode`

**Verification tip:** Always review the transcript before listening to the full audiobook to catch any OCR issues early.

## License

MIT
