#!/usr/bin/env python3
"""
Complete Voice Assistant with Ollama LLM, Whisper STT, and Bark TTS
Optimized for 3D artists - GPU-aware and resource-friendly
"""

import time
import threading
import numpy as np
import whisper
import sounddevice as sd
import torch
import logging
from queue import Queue
from rich.console import Console
from langchain.memory import ConversationBufferMemory
from langchain.chains import ConversationChain
from langchain.prompts import PromptTemplate
from langchain_community.llms import Ollama

# Import our TextToSpeechService
from tts_service import TextToSpeechService

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Initialize components with 3D-workflow-friendly GPU detection
console = Console()

def check_gpu_availability():
    """Smart GPU checker for 3D workflows"""
    if not torch.cuda.is_available():
        return "cpu", "CUDA not available"
    
    try:
        # Check available VRAM
        gpu_props = torch.cuda.get_device_properties(0)
        total_vram = gpu_props.total_memory / 1024**3
        allocated_vram = torch.cuda.memory_allocated() / 1024**3
        free_vram = total_vram - allocated_vram
        
        # Check GPU utilization (if nvidia-ml-py is available)
        try:
            import pynvml
            pynvml.nvmlInit()
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            utilization = pynvml.nvmlDeviceGetUtilizationRates(handle).gpu
            
            # Conservative approach for 3D work
            if free_vram > 3.0 and utilization < 70:
                return "cuda", f"GPU OK - {free_vram:.1f}GB free, {utilization}% util"
            else:
                return "cpu", f"GPU busy - {free_vram:.1f}GB free, {utilization}% util"
                
        except ImportError:
            # Fallback without nvidia-ml-py
            if free_vram > 2.0:
                return "cuda", f"GPU available - {free_vram:.1f}GB free"
            else:
                return "cpu", f"GPU low memory - {free_vram:.1f}GB free"
                
    except Exception as e:
        return "cpu", f"GPU check failed: {e}"

# Smart device selection
device, gpu_status = check_gpu_availability()
console.print(f"[green]🎯 3D-Optimized Voice Assistant")
console.print(f"[cyan]Device: {device.upper()} ({gpu_status})")

if device == "cuda":
    console.print(f"[green]GPU: {torch.cuda.get_device_name(0)}")

# Load models with device awareness
try:
    stt = whisper.load_model("base.en", device=device)
    logger.info(f"Whisper loaded on {device}")
    
    # Use fp16 only on GPU
    fp16_enabled = device == "cuda"
    console.print(f"[green]Whisper: base.en on {device.upper()}" + (" (fp16)" if fp16_enabled else ""))
    
except Exception as e:
    logger.warning(f"Failed to load Whisper on {device}, falling back to CPU")
    stt = whisper.load_model("base.en", device="cpu")
    device = "cpu"
    fp16_enabled = False

try:
    tts = TextToSpeechService()
    logger.info("TTS service initialized")
except Exception as e:
    logger.error(f"TTS initialization failed: {e}")
    raise

# Ollama setup with smart model selection
template = """
You are a helpful AI assistant for a 3D artist. Keep responses concise (under 25 words). 
You understand 3D workflows, rendering, and creative processes.

Conversation:
{history}

User: {input}
Assistant:
"""

PROMPT = PromptTemplate(input_variables=["history", "input"], template=template)

# Try upgraded model first, fallback gracefully
try:
    llm = Ollama(model="llama3.2:8b", base_url="http://localhost:11434")
    console.print("[green]LLM: llama3.2:8b")
    logger.info("Using llama3.2:8b")
except Exception as e:
    try:
        llm = Ollama(model="llama3.2:3b", base_url="http://localhost:11434") 
        console.print("[yellow]LLM: llama3.2:3b (fallback)")
        logger.info("Using llama3.2:3b")
    except Exception as e2:
        logger.error(f"Ollama connection failed: {e2}")
        raise

chain = ConversationChain(
    prompt=PROMPT,
    verbose=False,
    memory=ConversationBufferMemory(ai_prefix="Assistant:"),
    llm=llm,
)

def record_audio(stop_event, data_queue):
    """Audio recording with error handling"""
    def callback(indata, frames, time, status):
        if status:
            logger.warning(f"Audio status: {status}")
        data_queue.put(bytes(indata))

    try:
        with sd.RawInputStream(
            samplerate=16000, dtype="int16", channels=1, callback=callback
        ):
            while not stop_event.is_set():
                time.sleep(0.1)
    except Exception as e:
        logger.error(f"Audio recording error: {e}")
        console.print(f"[red]🎤 Audio error: {e}")

def transcribe(audio_np: np.ndarray) -> str:
    """GPU-aware transcription"""
    try:
        # Dynamic fp16 based on current device
        current_fp16 = fp16_enabled and device == "cuda"
        result = stt.transcribe(audio_np, fp16=current_fp16)
        text = result["text"].strip()
        
        if text:
            logger.info(f"Transcribed: {text}")
            return text
        else:
            return "Sorry, couldn't hear you clearly."
            
    except Exception as e:
        logger.error(f"Transcription error: {e}")
        return "Sorry, transcription failed."

def get_llm_response(text: str) -> str:
    """LLM response with error handling"""
    try:
        response = chain.predict(input=text)
        if response.startswith("Assistant:"):
            response = response[len("Assistant:"):].strip()
        
        logger.info(f"Response: {response}")
        return response
        
    except Exception as e:
        logger.error(f"LLM error: {e}")
        return "I'm having trouble right now. Try again in a moment."

def play_audio(sample_rate, audio_array):
    """Audio playback with error handling"""
    try:
        sd.play(audio_array, sample_rate)
        sd.wait()
    except Exception as e:
        logger.error(f"Audio playback error: {e}")
        console.print(f"[red]🔊 Playback error: {e}")

def main():
    """Main function optimized for 3D workflows"""
    console.print("[cyan]" + "="*60)
    console.print("[cyan]🎨 3D Artist Voice Assistant")
    console.print(f"[green]✓ Ready - Press Enter to start, Ctrl+C to exit")
    console.print("[cyan]" + "="*60)

    try:
        while True:
            console.input("\n[dim]Press Enter to record, then Enter again to stop...")

            # Recording
            data_queue = Queue()
            stop_event = threading.Event()
            recording_thread = threading.Thread(
                target=record_audio,
                args=(stop_event, data_queue),
            )
            recording_thread.start()

            input()  # Stop recording
            stop_event.set()
            recording_thread.join()

            # Process audio
            audio_data = b"".join(list(data_queue.queue))
            audio_np = (
                np.frombuffer(audio_data, dtype=np.int16).astype(np.float32) / 32768.0
            )

            if audio_np.size > 0:
                # Transcribe
                with console.status("[cyan]🎧 Listening...", spinner="dots"):
                    text = transcribe(audio_np)
                
                if text and "sorry" not in text.lower():
                    console.print(f"[yellow]👤 You: {text}")

                    # Generate response
                    with console.status("[cyan]🧠 Thinking...", spinner="dots"):
                        response = get_llm_response(text)
                        
                    # Generate speech
                    with console.status("[cyan]🔊 Speaking...", spinner="dots"):
                        try:
                            sample_rate, audio_array = tts.long_form_synthesize(response)
                        except Exception as e:
                            logger.error(f"TTS error: {e}")
                            console.print(f"[red]Speech synthesis failed: {e}")
                            continue

                    console.print(f"[cyan]🤖 Assistant: {response}")
                    play_audio(sample_rate, audio_array)
                else:
                    console.print(f"[red]❌ {text}")
            else:
                console.print("[red]❌ No audio detected - check your microphone")

    except KeyboardInterrupt:
        console.print("\n[yellow]👋 Goodbye!")
        
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        console.print(f"[red]💥 Error: {e}")

    console.print("[blue]Session ended.")

if __name__ == "__main__":
    main()
