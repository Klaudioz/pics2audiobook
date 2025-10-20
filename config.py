"""
Configuration file for Audiobook Generator
Contains model names and settings that may need updates
"""

# Gemini Models
GEMINI_OCR_MODEL = "gemini-2.0-flash"  # Used for OCR text extraction
GEMINI_QA_MODEL = "gemini-2.0-flash"   # Used for Q&A generation
GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"  # Used for text-to-speech

# Audio Settings
AUDIO_BITRATE = "128k"  # MP3 bitrate (128k, 192k, 256k, 320k)
AUDIO_SAMPLE_RATE = 24000  # TTS output sample rate (Hz)
AUDIO_CHANNELS = 1  # Mono audio

# Text Processing
MAX_TEXT_LENGTH_FOR_QA = 15000  # Character limit for Q&A analysis
TTS_CHUNK_SIZE = 4000  # Max characters per TTS chunk
TTS_CHUNK_OVERLAP = 200  # Character overlap between chunks for smooth transitions

# Supported Image Formats
SUPPORTED_FORMATS = {'.heic', '.heif', '.jpg', '.jpeg', '.png', '.tiff', '.tif', '.bmp'}

# Image Sorting Options
SORT_BY_FILENAME = "filename"
SORT_BY_DATE_MODIFIED = "modified"
SORT_BY_DATE_CREATED = "created"

# Default Settings
DEFAULT_NUM_QUESTIONS = 10
DEFAULT_LANGUAGE = "en"
DEFAULT_SORT_ORDER = SORT_BY_FILENAME

# API Retry Settings
MAX_RETRIES = 3
RETRY_BACKOFF_MAX = 5  # Max seconds for exponential backoff
RANDOMIZE_API_KEYS = True  # Randomize API key order for even load distribution
AUTO_ROTATE_KEYS = True  # Rotate to next key after each successful call for load balancing
