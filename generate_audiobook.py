#!/usr/bin/env python3
"""
Audiobook Generator from Book Photos
Extracts text using Gemini Vision API, generates Q&A, and creates audiobook with Gemini TTS
"""

import argparse
import json
import os
import sys
import time
import base64
import wave
import subprocess
import logging
import random
import re
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Tuple, Optional
import tempfile
import shutil

from dotenv import load_dotenv
from PIL import Image
import pillow_heif
from google import genai
from google.genai import types
from google.api_core import exceptions as google_exceptions
from tqdm import tqdm

import config


class GeminiAPIRotator:
    """Manages multiple Gemini API keys with automatic rotation on rate limits"""
    
    def __init__(self, api_keys: List[str], randomize: bool = True):
        if not api_keys:
            raise ValueError("At least one Gemini API key is required")
        
        # Randomize key order to distribute load evenly at startup
        if randomize and len(api_keys) > 1:
            api_keys = api_keys.copy()  # Don't modify original list
            random.shuffle(api_keys)
            logging.info(f"Randomized {len(api_keys)} API keys for initial load distribution")
        
        self.api_keys = api_keys
        self.current_index = 0
        self.clients = []
        self.key_usage_count = {i: 0 for i in range(len(api_keys))}  # Track usage per key
        self.key_success_count = {i: 0 for i in range(len(api_keys))}  # Track successful calls
        self.key_error_count = {i: 0 for i in range(len(api_keys))}  # Track failed calls
        
        for key in api_keys:
            self.clients.append(genai.Client(api_key=key))
        
        auto_rotate_status = "with round-robin rotation" if config.AUTO_ROTATE_KEYS and len(api_keys) > 1 else ""
        logging.info(f"Initialized {len(api_keys)} Gemini API key(s) {auto_rotate_status}")
        print(f"✓ Initialized {len(api_keys)} Gemini API key(s) {auto_rotate_status}")
    
    def get_client(self, auto_rotate: bool = False) -> genai.Client:
        """Get current Gemini client and track usage"""
        current_key = self.current_index
        client = self.clients[current_key]
        self.key_usage_count[current_key] += 1
        
        # Auto-rotate to next key for load distribution (if enabled)
        if auto_rotate and len(self.api_keys) > 1:
            old_index = current_key
            self.current_index = (self.current_index + 1) % len(self.api_keys)
            logging.debug(f"Auto-rotated from key #{old_index + 1} to key #{self.current_index + 1}")
        
        return client
    
    def record_success(self):
        """Record successful API call for current key"""
        self.key_success_count[self.current_index] += 1
    
    def record_error(self):
        """Record failed API call for current key"""
        self.key_error_count[self.current_index] += 1
    
    def rotate(self, random_rotation: bool = True):
        """Rotate to next API key (randomly or sequentially)"""
        old_index = self.current_index
        
        if random_rotation and len(self.api_keys) > 1:
            # Pick a random different key
            available_indices = [i for i in range(len(self.api_keys)) if i != self.current_index]
            self.current_index = random.choice(available_indices)
        else:
            # Sequential rotation
            self.current_index = (self.current_index + 1) % len(self.api_keys)
        
        logging.warning(f"Rotated from key #{old_index + 1} (used {self.key_usage_count[old_index]} times) to key #{self.current_index + 1}")
        print(f"⚠ Rotated to API key #{self.current_index + 1}")
    
    def get_usage_stats(self) -> Dict[int, int]:
        """Get usage statistics for all keys"""
        return self.key_usage_count.copy()
    
    def get_performance_report(self) -> str:
        """Generate concise performance report for all API keys"""
        report = []
        
        for i in range(len(self.api_keys)):
            calls = self.key_usage_count[i]
            success = self.key_success_count[i]
            
            if calls > 0:
                success_rate = (success / calls * 100) if calls > 0 else 0
                report.append(f"  Key #{i+1}: {success}/{calls} ({success_rate:.0f}%)")
        
        return "\n".join(report) if report else "  No API calls made"
    
    def generate_content(self, model: str, contents, max_retries: int = 3, **kwargs):
        """Generate content with automatic retry and key rotation"""
        retries = 0
        last_error = None
        
        while retries < max_retries * len(self.api_keys):
            try:
                client = self.get_client(auto_rotate=config.AUTO_ROTATE_KEYS)
                response = client.models.generate_content(
                    model=model,
                    contents=contents,
                    **kwargs
                )
                self.record_success()
                return response
            except (google_exceptions.ResourceExhausted, google_exceptions.TooManyRequests) as e:
                last_error = e
                logging.warning(f"Rate limit hit: {e}")
                print(f"⚠ Rate limit hit, rotating API key...")
                self.rotate()
                retries += 1
                time.sleep(2 ** min(retries, 5))  # Exponential backoff
            except Exception as e:
                logging.error(f"Error during content generation: {e}")
                print(f"✗ Error: {e}")
                raise
        
        raise Exception(f"All API keys exhausted after {retries} retries. Last error: {last_error}")


class AudiobookGenerator:
    """Main audiobook generator class"""
    
    SUPPORTED_FORMATS = config.SUPPORTED_FORMATS
    
    def __init__(self, language: str, output_path: str, voice_name: str = None, 
                 num_questions: int = 10, sort_order: str = config.DEFAULT_SORT_ORDER):
        # Check .env file exists
        env_path = Path('.env')
        if not env_path.exists():
            print("✗ Error: .env file not found")
            print("  Copy .env.example to .env and add your API keys")
            sys.exit(1)
        
        load_dotenv()
        
        # Initialize Gemini with multiple keys
        gemini_keys = os.getenv('GEMINI_API_KEYS', '').split(',')
        gemini_keys = [k.strip() for k in gemini_keys if k.strip()]
        self.gemini = GeminiAPIRotator(gemini_keys, randomize=config.RANDOMIZE_API_KEYS)
        
        # Get voice for language (from env or parameter)
        if voice_name:
            self.voice_name = voice_name
        else:
            voice_key = f"VOICE_{language.upper()}"
            self.voice_name = os.getenv(voice_key, 'Puck')  # Default to Puck
        
        self.language = language
        self.output_path = Path(output_path)
        self.temp_dir = None
        self.num_questions = num_questions
        self.sort_order = sort_order
        self.extracted_text = ""  # Store extracted text for backup
        
        # Register HEIF opener
        pillow_heif.register_heif_opener()
        
        logging.info(f"Initialized for language: {language}, voice: {self.voice_name}")
        print(f"✓ Initialized for language: {language}")
        print(f"✓ Using Gemini TTS voice: {self.voice_name}")
    
    def load_and_prepare_images(self, photos_dir: Path, page_range: Optional[Tuple[int, int]] = None) -> List[Tuple[Path, Image.Image]]:
        """Load and prepare all images from photos directory"""
        print("\n📸 Loading images...")
        
        image_files = []
        for ext in self.SUPPORTED_FORMATS:
            image_files.extend(photos_dir.glob(f"*{ext}"))
            image_files.extend(photos_dir.glob(f"*{ext.upper()}"))
        
        # Sort images based on sort_order parameter
        if self.sort_order == config.SORT_BY_FILENAME:
            image_files = sorted(set(image_files), key=lambda p: p.name)
            sort_desc = "filename"
        elif self.sort_order == config.SORT_BY_DATE_MODIFIED:
            image_files = sorted(set(image_files), key=lambda p: p.stat().st_mtime)
            sort_desc = "date modified"
        elif self.sort_order == config.SORT_BY_DATE_CREATED:
            image_files = sorted(set(image_files), key=lambda p: p.stat().st_birthtime)
            sort_desc = "date created"
        else:
            # Default to filename if invalid option
            image_files = sorted(set(image_files), key=lambda p: p.name)
            sort_desc = "filename (fallback)"
            logging.warning(f"Invalid sort order '{self.sort_order}', using filename")
        
        if not image_files:
            logging.error(f"No images found in {photos_dir}")
            raise FileNotFoundError(f"No images found in {photos_dir}")
        
        total_images = len(image_files)
        logging.info(f"Found {total_images} images (sorted by {sort_desc})")
        print(f"✓ Found {total_images} images (sorted by {sort_desc})")
        
        # Apply page range if in test mode
        if page_range:
            start_page, end_page = page_range
            if start_page < 1 or end_page > total_images:
                raise ValueError(f"Invalid page range {start_page}-{end_page}. Available pages: 1-{total_images}")
            if start_page > end_page:
                raise ValueError(f"Start page ({start_page}) must be <= end page ({end_page})")
            
            # Convert to 0-indexed and slice
            image_files = image_files[start_page-1:end_page]
            print(f"✓ Test mode: Processing pages {start_page}-{end_page} of {total_images}")
        
        prepared_images = []
        for img_path in tqdm(image_files, desc="Preparing images"):
            try:
                img = Image.open(img_path)
                
                # Handle orientation
                if hasattr(img, '_getexif') and img._getexif():
                    exif = img._getexif()
                    orientation = exif.get(274)  # 274 is orientation tag
                    if orientation:
                        rotations = {3: 180, 6: 270, 8: 90}
                        if orientation in rotations:
                            img = img.rotate(rotations[orientation], expand=True)
                
                # Convert HEIC/HEIF to RGB
                if img.mode not in ('RGB', 'L'):
                    img = img.convert('RGB')
                
                prepared_images.append((img_path, img))
            except Exception as e:
                logging.warning(f"Could not process {img_path.name}: {e}")
                print(f"\n⚠ Warning: Could not process {img_path.name}: {e}")
                continue
        
        return prepared_images
    
    def extract_text_from_images(self, images: List[Tuple[Path, Image.Image]]) -> str:
        """Extract text from all images using Gemini Vision API"""
        print("\n📝 Extracting text with Gemini OCR...")
        
        prompt = """Extract all readable text from this book page image.

CRITICAL - Reading Order:
- Read text from LEFT TO RIGHT, TOP TO BOTTOM (like reading a normal book page)
- If the page has multiple columns, read the LEFT column completely first, then the RIGHT column
- Process text in natural reading order as if you were reading the book yourself
- Never start with the right side and then go back to the left side

Rules:
- Extract ONLY the main body text content of the book
- IGNORE and DO NOT include:
  * Page numbers (at top, bottom, or sides)
  * Headers and footers
  * Footnotes and reference numbers
  * Decorative images and illustrations
  * Chapter numbers if they appear alone
- DO include:
  * Chapter titles if they are part of the narrative
  * All paragraph text
  * Dialogue and quotes
- Maintain paragraph structure and line breaks
- Return clean, continuous text
- If the page is blank or only contains images/page numbers, return "BLANK_PAGE"
"""
        
        all_text = []
        page_map = []  # Track which text came from which page
        
        for page_num, (img_path, img) in enumerate(tqdm(images, desc="OCR Processing"), 1):
            try:
                logging.info(f"Processing page {page_num}/{len(images)}: {img_path.name}")
                
                response = self.gemini.generate_content(
                    model=config.GEMINI_OCR_MODEL,
                    contents=[prompt, img]
                )
                self.gemini.record_success()  # Track successful call
                text = response.text.strip()
                
                if text and text != "BLANK_PAGE":
                    char_count = len(text)
                    word_count = len(text.split())
                    logging.info(f"Page {page_num} ({img_path.name}): Extracted {char_count} chars, {word_count} words")
                    all_text.append(f"\n{text}\n")
                    page_map.append({
                        'page_num': page_num,
                        'filename': img_path.name,
                        'char_count': char_count,
                        'word_count': word_count,
                        'start_pos': sum(len(t) for t in all_text[:-1]),
                        'end_pos': sum(len(t) for t in all_text)
                    })
                else:
                    logging.info(f"Page {page_num} ({img_path.name}): Blank page or only images")
                    
            except Exception as e:
                self.gemini.record_error()  # Track failed call
                logging.error(f"Error processing page {page_num} ({img_path.name}): {e}")
                print(f"\n⚠ Error processing {img_path.name}: {e}")
                continue
        
        full_text = "\n".join(all_text)
        logging.info(f"Extracted {len(full_text)} characters from {len(all_text)} pages")
        logging.info(f"Page map: {len(page_map)} pages with text content")
        
        # Save page map to instance variable for transcript
        self.page_map = page_map
        
        print(f"✓ Extracted {len(full_text)} characters")
        
        return full_text
    
    def analyze_and_generate_qa(self, text: str) -> Dict:
        """Analyze content and generate Q&A"""
        print("\n🧠 Analyzing content and generating Q&A...")
        
        # Language-specific instructions
        lang_instructions = {
            'es': 'Responde en español',
            'fr': 'Répondez en français',
            'it': 'Rispondi in italiano',
            'de': 'Antworte auf Deutsch',
            'pt': 'Responda em português',
            'en': 'Respond in English'
        }
        
        lang_instruction = lang_instructions.get(self.language, lang_instructions['en'])
        
        prompt = f"""{lang_instruction}. Analyze this book text and provide:

1. Target age range (e.g., "6-8 years", "12-15 years", "Adult")
2. Brief summary (2-3 sentences)
3. Exactly {self.num_questions} comprehension questions with answers, appropriate for the age range

IMPORTANT: Write the entire response (age_range, summary, questions, and answers) in {self.language.upper()} language.

Book text:
{text[:config.MAX_TEXT_LENGTH_FOR_QA]}  # Limit to avoid token limits

Return as JSON:
{{
  "age_range": "...",
  "summary": "...",
  "questions": [
    {{"question": "...", "answer": "...", "difficulty": "easy|medium|hard"}}
  ]
}}

Generate exactly {self.num_questions} questions.
"""
        
        try:
            response = self.gemini.generate_content(
                model=config.GEMINI_QA_MODEL,
                contents=prompt
            )
            self.gemini.record_success()  # Track successful call
            result_text = response.text.strip()
            
            # Extract JSON from markdown code blocks if present
            if "```json" in result_text:
                result_text = result_text.split("```json")[1].split("```")[0].strip()
            elif "```" in result_text:
                result_text = result_text.split("```")[1].split("```")[0].strip()
            
            qa_data = json.loads(result_text)
            logging.info(f"Generated {len(qa_data.get('questions', []))} questions for age range: {qa_data.get('age_range', 'Unknown')}")
            print(f"✓ Generated {len(qa_data.get('questions', []))} questions")
            print(f"✓ Target age range: {qa_data.get('age_range', 'Unknown')}")
            
            return qa_data
            
        except Exception as e:
            self.gemini.record_error()  # Track failed call
            logging.error(f"Could not generate Q&A: {e}")
            print(f"⚠ Warning: Could not generate Q&A: {e}")
            return {
                "age_range": "Unknown",
                "summary": "Summary generation failed",
                "questions": []
            }
    
    def save_transcript(self, text: str, include_page_map: bool = True):
        """Save transcript as plain text file"""
        transcript_path = self.output_path.with_suffix('.txt').with_name(f"{self.output_path.stem}_transcript.txt")
        try:
            with open(transcript_path, 'w', encoding='utf-8') as f:
                # Write only the extracted text, nothing else
                f.write(text.strip())
            logging.info(f"Transcript saved to: {transcript_path}")
            print(f"✓ Transcript saved to: {transcript_path}")
            return transcript_path
        except Exception as e:
            logging.error(f"Failed to save transcript: {e}")
            return None
    
    def get_translations(self, language: str) -> Dict[str, str]:
        """Generate UI translations for the given language using LLM"""
        
        # Check cache first
        if hasattr(self, '_translations_cache'):
            return self._translations_cache
        
        prompt = f"""Generate translations for audiobook Q&A file headers in {language} language.

Return ONLY a JSON object with these exact keys translated to {language}:

{{
  "qa_title": "AUDIOBOOK Q&A",
  "age_range": "Age Range", 
  "summary": "SUMMARY",
  "questions": "COMPREHENSION QUESTIONS",
  "question": "Question",
  "answer": "Answer",
  "questions_count": "questions",
  "difficulty_easy": "EASY",
  "difficulty_medium": "MEDIUM", 
  "difficulty_hard": "HARD"
}}

Rules:
- Translate ALL values to {language}
- Keep keys in English (unchanged)
- Use appropriate formality for {language}
- Return ONLY the JSON, no markdown or explanations"""

        try:
            response = self.gemini.generate_content(
                model=config.GEMINI_QA_MODEL,
                contents=prompt
            )
            self.gemini.record_success()
            
            result_text = response.text.strip()
            
            # Clean markdown formatting
            if "```json" in result_text:
                result_text = result_text.split("```json")[1].split("```")[0].strip()
            elif "```" in result_text:
                result_text = result_text.split("```")[1].split("```")[0].strip()
            
            translations = json.loads(result_text)
            
            # Cache for reuse
            self._translations_cache = translations
            
            logging.info(f"Generated translations for language: {language}")
            return translations
            
        except Exception as e:
            logging.warning(f"Failed to generate translations for {language}, using English: {e}")
            # Fallback to English
            return {
                "qa_title": "AUDIOBOOK Q&A",
                "age_range": "Age Range",
                "summary": "SUMMARY", 
                "questions": "COMPREHENSION QUESTIONS",
                "question": "Question",
                "answer": "Answer",
                "questions_count": "questions",
                "difficulty_easy": "EASY",
                "difficulty_medium": "MEDIUM",
                "difficulty_hard": "HARD"
            }
    
    def clean_text_for_tts(self, text: str) -> str:
        """Remove footnote markers and other TTS-unfriendly characters"""
        # Remove superscript numbers (¹²³⁴⁵⁶⁷⁸⁹⁰)
        text = re.sub(r'[¹²³⁴⁵⁶⁷⁸⁹⁰]+', '', text)
        
        # Remove bracketed numbers like [1], [2], etc.
        text = re.sub(r'\[\d+\]', '', text)
        
        # Remove multiple consecutive spaces
        text = re.sub(r' +', ' ', text)
        
        logging.info("Cleaned text: removed footnote markers and extra spaces")
        return text
    
    def smart_chunk_text(self, text: str, max_size: int = 4000, overlap: int = 200) -> List[str]:
        """
        Split text at natural boundaries (paragraphs/sentences) for smoother audio transitions.
        
        Args:
            text: Text to split
            max_size: Maximum characters per chunk
            overlap: Character overlap between chunks for context continuity
            
        Returns:
            List of text chunks split at natural boundaries
        """
        chunks = []
        start = 0
        text_len = len(text)
        
        while start < text_len:
            # Calculate potential end position
            end = min(start + max_size, text_len)
            
            # If we're not at the end of the text, find a natural break point
            if end < text_len:
                # Try to find paragraph break first (double newline)
                last_para = text.rfind('\n\n', start, end)
                if last_para > start + max_size // 2:  # Only if it's not too early
                    end = last_para + 2
                    logging.debug(f"Chunk break at paragraph boundary (pos {end})")
                else:
                    # Try sentence boundaries
                    best_break = -1
                    for punct in ['. ', '! ', '? ', '.\n', '!\n', '?\n']:
                        last_sent = text.rfind(punct, start + max_size // 2, end)
                        if last_sent > best_break:
                            best_break = last_sent
                    
                    if best_break > start:
                        # Find the punctuation length to include it
                        for punct in ['. ', '! ', '? ', '.\n', '!\n', '?\n']:
                            if text[best_break:best_break+len(punct)] == punct:
                                end = best_break + len(punct)
                                logging.debug(f"Chunk break at sentence boundary (pos {end})")
                                break
            
            # Extract chunk
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
                logging.debug(f"Created chunk {len(chunks)}: {len(chunk)} chars, starts at {start}")
            
            # Move start position with overlap for context continuity
            if end < text_len:
                start = max(start + 1, end - overlap)
            else:
                start = text_len
        
        logging.info(f"Smart chunking: created {len(chunks)} chunks with natural boundaries")
        return chunks
    
    def generate_audio(self, text: str) -> List[Path]:
        """Generate audio files using Gemini TTS"""
        print("\n🎙️ Generating audio with Gemini TTS...")
        
        # Clean text: remove footnote markers and other TTS-unfriendly content
        clean_text = self.clean_text_for_tts(text)
        
        # Split text into smart chunks at natural boundaries for smoother transitions
        text_chunks = self.smart_chunk_text(clean_text, 
                                            max_size=config.TTS_CHUNK_SIZE,
                                            overlap=config.TTS_CHUNK_OVERLAP)
        
        audio_files = []
        self.temp_dir = Path(tempfile.mkdtemp())
        failed_chunks = []
        
        # Track cumulative position for page mapping (approximate since we cleaned the text)
        cumulative_pos = 0
        
        for i, chunk in enumerate(tqdm(text_chunks, desc="TTS Generation")):
            # Calculate approximate chunk boundaries
            chunk_start = cumulative_pos
            chunk_end = chunk_start + len(chunk)
            cumulative_pos = chunk_end
            
            # Find pages in this chunk (approximate mapping)
            pages_in_chunk = []
            if hasattr(self, 'page_map'):
                for page in self.page_map:
                    # Use approximate matching since text was cleaned
                    if (page['start_pos'] < chunk_end and page['end_pos'] > chunk_start):
                        pages_in_chunk.append(f"{page['page_num']}({page['filename']})")
            
            pages_str = ", ".join(pages_in_chunk) if pages_in_chunk else "unknown"
            logging.info(f"TTS chunk {i+1}/{len(text_chunks)}: {len(chunk)} chars, pages: {pages_str}")
            
            # Retry logic with API key rotation
            max_retries = min(config.MAX_RETRIES, len(self.gemini.api_keys))
            chunk_success = False
            
            for retry in range(max_retries):
                try:
                    if retry > 0:
                        wait_time = min(2 ** retry, config.RETRY_BACKOFF_MAX)
                        logging.info(f"Retrying chunk {i+1} (attempt {retry+1}/{max_retries}) after {wait_time}s wait...")
                        time.sleep(wait_time)
                    
                    client = self.gemini.get_client(auto_rotate=config.AUTO_ROTATE_KEYS)
                    response = client.models.generate_content(
                        model=config.GEMINI_TTS_MODEL,
                        contents=chunk,
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                        voice_name=self.voice_name,
                                    )
                                )
                            ),
                        )
                    )
                    
                    # Extract audio data
                    audio_data = response.candidates[0].content.parts[0].inline_data.data
                    
                    # Save as WAV file
                    temp_file = self.temp_dir / f"chunk_{i:04d}.wav"
                    with wave.open(str(temp_file), "wb") as wf:
                        wf.setnchannels(config.AUDIO_CHANNELS)
                        wf.setsampwidth(2)  # 16-bit
                        wf.setframerate(config.AUDIO_SAMPLE_RATE)
                        wf.writeframes(audio_data)
                    
                    audio_files.append(temp_file)
                    self.gemini.record_success()  # Track successful TTS call
                    logging.info(f"✓ Generated audio chunk {i+1}/{len(text_chunks)} - Pages: {pages_str}")
                    chunk_success = True
                    break  # Success, exit retry loop
                    
                except (google_exceptions.ResourceExhausted, google_exceptions.TooManyRequests) as e:
                    self.gemini.record_error()  # Track failed call
                    logging.warning(f"Rate limit hit on chunk {i+1} (attempt {retry+1}/{max_retries}): {e}")
                    if retry < max_retries - 1:
                        logging.info(f"Rotating to next API key...")
                        self.gemini.rotate(random_rotation=True)  # Use random rotation
                    else:
                        logging.error(f"✗ All retries exhausted for chunk {i+1} (pages: {pages_str})")
                        failed_chunks.append({
                            'chunk': i+1, 
                            'pages': pages_str, 
                            'error': f"Rate limit exceeded after {max_retries} attempts"
                        })
                        
                except Exception as e:
                    self.gemini.record_error()  # Track failed call
                    logging.error(f"✗ Error on chunk {i+1} (attempt {retry+1}/{max_retries}, pages: {pages_str}): {e}")
                    if retry < max_retries - 1:
                        logging.info(f"Rotating to next API key...")
                        self.gemini.rotate(random_rotation=True)  # Use random rotation
                    else:
                        logging.error(f"✗ All retries exhausted for chunk {i+1}")
                        failed_chunks.append({'chunk': i+1, 'pages': pages_str, 'error': str(e)})
            
            if not chunk_success:
                print(f"\n⚠ Failed to generate audio for chunk {i+1} (pages {pages_str}) after {max_retries} attempts")
        
        if failed_chunks:
            logging.warning(f"Failed to generate {len(failed_chunks)} audio chunks: {failed_chunks}")
            print(f"\n⚠ Warning: {len(failed_chunks)} audio chunks failed to generate")
        
        return audio_files
    
    def concatenate_audio(self, audio_files: List[Path]):
        """Concatenate audio files into single MP3 using ffmpeg"""
        print("\n🎵 Concatenating audio files...")
        
        # Create a file list for ffmpeg
        list_file = self.temp_dir / "filelist.txt"
        with open(list_file, 'w') as f:
            for audio_file in audio_files:
                # ffmpeg concat demuxer requires this format
                f.write(f"file '{audio_file.absolute()}'\n")
        
        # Use ffmpeg to concatenate
        try:
            subprocess.run([
                'ffmpeg',
                '-f', 'concat',
                '-safe', '0',
                '-i', str(list_file),
                '-c:a', 'libmp3lame',
                '-b:a', config.AUDIO_BITRATE,
                '-y',  # Overwrite output file
                str(self.output_path)
            ], check=True, capture_output=True, text=True)
            
            logging.info(f"Audiobook saved to: {self.output_path}")
            print(f"✓ Audiobook saved to: {self.output_path}")
        except subprocess.CalledProcessError as e:
            logging.error(f"Error concatenating audio: {e.stderr}")
            print(f"✗ Error concatenating audio: {e.stderr}")
            raise
        except FileNotFoundError:
            logging.error("ffmpeg not found")
            print("✗ Error: ffmpeg not found. Please install ffmpeg.")
            raise
    
    def cleanup(self):
        """Clean up temporary files"""
        if self.temp_dir and self.temp_dir.exists():
            shutil.rmtree(self.temp_dir)
    
    def save_qa_as_text(self, qa_data: Dict, output_path: Path):
        """Save Q&A data as a readable text file"""
        txt_output = output_path.with_suffix('.txt').with_name(f"{output_path.stem}_qa.txt")
        
        # Get translations dynamically
        trans = self.get_translations(self.language)
        
        with open(txt_output, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write(f"{trans['qa_title']}\n")
            f.write("=" * 80 + "\n\n")
            
            f.write(f"{trans['age_range']}: {qa_data.get('age_range', 'Unknown')}\n\n")
            
            f.write(f"{trans['summary']}\n")
            f.write("-" * 80 + "\n")
            f.write(f"{qa_data.get('summary', 'No summary available')}\n\n")
            
            questions = qa_data.get('questions', [])
            if questions:
                f.write(f"{trans['questions']} ({len(questions)} {trans['questions_count']})\n")
                f.write("=" * 80 + "\n\n")
                
                for i, q in enumerate(questions, 1):
                    difficulty_key = q.get('difficulty', 'medium').lower()
                    # Use new flat structure: difficulty_easy, difficulty_medium, difficulty_hard
                    difficulty_label = trans.get(f'difficulty_{difficulty_key}', difficulty_key.upper())
                    f.write(f"{trans['question']} {i} [{difficulty_label}]:\n")
                    f.write(f"{q.get('question', 'N/A')}\n\n")
                    f.write(f"{trans['answer']}:\n")
                    f.write(f"{q.get('answer', 'N/A')}\n")
                    f.write("\n" + "-" * 80 + "\n\n")
        
        logging.info(f"Q&A text file saved to: {txt_output}")
        return txt_output
    
    def get_audio_duration(self, audio_path: Path) -> float:
        """Get audio duration in seconds using ffmpeg"""
        try:
            result = subprocess.run([
                'ffprobe',
                '-v', 'error',
                '-show_entries', 'format=duration',
                '-of', 'default=noprint_wrappers=1:nokey=1',
                str(audio_path)
            ], capture_output=True, text=True, check=True)
            return float(result.stdout.strip())
        except Exception as e:
            logging.warning(f"Could not determine audio duration: {e}")
            return 0.0
    
    def format_duration(self, seconds: float) -> str:
        """Format duration in seconds to HH:MM:SS"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        
        if hours > 0:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        else:
            return f"{minutes:02d}:{secs:02d}"
    
    def generate(self, photos_dir: Path, page_range: Optional[Tuple[int, int]] = None):
        """Main generation pipeline"""
        start_time = time.time()
        
        try:
            logging.info(f"Starting audiobook generation - Output: {self.output_path}")
            
            # Step 1: Load images
            images = self.load_and_prepare_images(photos_dir, page_range)
            
            # Step 2: Extract text
            text = self.extract_text_from_images(images)
            
            if not text.strip():
                logging.error("No text extracted from images")
                raise ValueError("No text extracted from images")
            
            # Store text for potential backup
            self.extracted_text = text
            
            # Count words
            word_count = len(text.split())
            
            # Step 3: Generate Q&A
            qa_data = self.analyze_and_generate_qa(text)
            
            # Save Q&A as readable text file
            txt_output = self.save_qa_as_text(qa_data, self.output_path)
            print(f"✓ Q&A saved to: {txt_output}")
            
            # Always save transcript for reference
            transcript_file = self.save_transcript(text)
            
            # Step 4: Generate audio
            try:
                audio_files = self.generate_audio(text)
            except Exception as e:
                logging.error(f"TTS generation failed completely: {e}")
                print(f"\n✗ TTS generation failed completely. Check transcript file.")
                raise
            
            if not audio_files:
                logging.error("No audio files generated")
                raise ValueError("No audio files generated")
            
            logging.info(f"Generated {len(audio_files)} audio chunks")
            
            # Step 5: Concatenate
            self.concatenate_audio(audio_files)
            
            # Get audio duration
            audio_duration = self.get_audio_duration(self.output_path)
            duration_str = self.format_duration(audio_duration)
            
            # Calculate processing time
            processing_time = time.time() - start_time
            processing_str = self.format_duration(processing_time)
            
            # Get API key usage stats
            key_usage = self.gemini.get_usage_stats()
            total_api_calls = sum(key_usage.values())
            
            # Print summary
            print("\n" + "=" * 80)
            print("📊 GENERATION SUMMARY")
            print("=" * 80)
            print(f"📄 Pages processed: {len(images)}")
            print(f"📝 Total words: {word_count:,}")
            print(f"🎵 Audio duration: {duration_str}")
            print(f"⏱️  Processing time: {processing_str}")
            print(f"🔑 API calls: {total_api_calls} total across {len(key_usage)} keys")
            print(f"📁 Output file: {self.output_path}")
            print(f"📋 Q&A file: {txt_output}")
            print(f"📝 Transcript: {transcript_file}")
            
            # API performance report
            perf_report = self.gemini.get_performance_report()
            if perf_report and perf_report != "  No API calls made":
                print(f"🔑 API key performance:")
                print(perf_report)
            
            print("=" * 80)
            
            logging.info(f"API key performance:\n{perf_report}")
            logging.info(f"Generation summary - Pages: {len(images)}, Words: {word_count}, Duration: {duration_str}, Processing: {processing_str}")
            logging.info("Audiobook generation complete!")
            print("\n✅ Audiobook generation complete!")
            
        except Exception as e:
            logging.error(f"Audiobook generation failed: {e}", exc_info=True)
            raise
        finally:
            self.cleanup()


def main():
    parser = argparse.ArgumentParser(description="Generate audiobook from book photos")
    parser.add_argument('--language', required=True, help='Language code (en, es, fr, it, etc.)')
    parser.add_argument('--output', required=True, help='Output MP3 file path')
    parser.add_argument('--photos-dir', default='photos', help='Directory containing photos (default: photos)')
    parser.add_argument('--test-mode', metavar='START-END', help='Test mode: process only a page range (e.g., 3-5)')
    parser.add_argument('--voice', help='Gemini TTS voice name (overrides .env setting)')
    parser.add_argument('--num-questions', type=int, default=config.DEFAULT_NUM_QUESTIONS, 
                        help=f'Number of Q&A questions to generate (default: {config.DEFAULT_NUM_QUESTIONS})')
    parser.add_argument('--sort-order', choices=[config.SORT_BY_FILENAME, config.SORT_BY_DATE_MODIFIED, config.SORT_BY_DATE_CREATED],
                        default=config.DEFAULT_SORT_ORDER,
                        help=f'Image sorting method (default: {config.DEFAULT_SORT_ORDER})')
    
    args = parser.parse_args()
    
    # Setup logging directory
    log_dir = Path('logs')
    log_dir.mkdir(exist_ok=True)
    
    # Setup logging
    log_filename = log_dir / f"audiobook_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_filename, encoding='utf-8'),
            logging.StreamHandler()
        ]
    )
    
    logging.info("=" * 80)
    logging.info("Audiobook Generator Started")
    logging.info(f"Command: {' '.join(sys.argv)}")
    logging.info(f"Log file: {log_filename}")
    logging.info("=" * 80)
    
    photos_dir = Path(args.photos_dir)
    photos_dir.mkdir(exist_ok=True)
    logging.info(f"Photos directory ready: {photos_dir}")
    
    # Parse page range if in test mode
    page_range = None
    if args.test_mode:
        try:
            start, end = map(int, args.test_mode.split('-'))
            page_range = (start, end)
            logging.info(f"Test mode enabled: Pages {start}-{end}")
            print(f"🧪 Test mode enabled: Pages {start}-{end}")
        except ValueError:
            logging.error(f"Invalid test mode format: {args.test_mode}")
            print(f"✗ Error: Invalid test mode format. Use: --test-mode START-END (e.g., --test-mode 3-5)")
            sys.exit(1)
    
    try:
        generator = AudiobookGenerator(
            args.language, 
            args.output, 
            voice_name=args.voice,
            num_questions=args.num_questions,
            sort_order=args.sort_order
        )
        generator.generate(photos_dir, page_range)
        logging.info("Program completed successfully")
    except Exception as e:
        logging.error(f"Program failed: {e}", exc_info=True)
        print(f"\n✗ Fatal error: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
