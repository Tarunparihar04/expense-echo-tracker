import os
import io
import logging
from PIL import Image, ImageOps
from transformers import TrOCRProcessor, VisionEncoderDecoderModel
import google.generativeai as genai
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Initialize Gemini
GEMINI_KEY = os.getenv("GEMINI_API_KEY")
if GEMINI_KEY:
    genai.configure(api_key=GEMINI_KEY)
    logger.info("✅ Gemini API configured successfully.")
else:
    logger.warning("⚠️ GEMINI_API_KEY not found in environment variables.")

# Use latest model for free multimodal OCR
GEMINI_MODEL = "models/gemini-2.5-flash"


# -------------------- IMAGE PREPROCESSING -------------------- #
def preprocess_receipt_image(image_path, output_path=None):
    """Basic preprocessing for better OCR accuracy."""
    try:
        image = Image.open(image_path).convert("RGB")
        max_dimension = 1600
        width, height = image.size
        if max(width, height) > max_dimension:
            scale = max_dimension / max(width, height)
            image = image.resize((int(width * scale), int(height * scale)), Image.LANCZOS)

        image = ImageOps.grayscale(image)
        image = ImageOps.autocontrast(image)

        if output_path:
            image.save(output_path)
            logger.info(f"Preprocessed image saved to {output_path}")

        return image
    except Exception as e:
        logger.error(f"Error preprocessing image: {e}")
        return None


# -------------------- GEMINI OCR -------------------- #
def extract_text_with_gemini(image_path):
    """Extract text using Gemini 2.5 Flash multimodal OCR."""
    try:
        model = genai.GenerativeModel(GEMINI_MODEL)
        with open(image_path, "rb") as f:
            img_bytes = f.read()

        prompt = (
            "You are a powerful OCR and receipt understanding model. "
            "Extract all visible text clearly from this image — focus on vendor, date, and total amount. "
            "Output plain text only, no explanations."
        )

        response = model.generate_content([prompt, {"mime_type": "image/jpeg", "data": img_bytes}])
        text = response.text.strip() if response and hasattr(response, "text") else None

        if text:
            logger.info("✅ Successfully extracted text using Gemini OCR.")
            return text
        else:
            logger.warning("Gemini returned empty OCR text.")
            return None

    except Exception as e:
        logger.error(f"Gemini OCR error: {e}")
        return None


# -------------------- TrOCR OCR (Offline Dual Model) -------------------- #
def extract_text_with_trocr(image_path, model_dir="./models"):
    """Try printed TrOCR first, then fallback to handwritten."""
    try:
        printed_dir = os.path.join(model_dir, "printed")
        handwritten_dir = os.path.join(model_dir, "handwritten")

        def run_trocr(subdir):
            proc_path = os.path.join(subdir, "processor")
            model_path = os.path.join(subdir, "model")
            if not (os.path.exists(proc_path) and os.path.exists(model_path)):
                logger.warning(f"❌ Missing TrOCR files in {subdir}")
                return None
            processor = TrOCRProcessor.from_pretrained(proc_path)
            model = VisionEncoderDecoderModel.from_pretrained(model_path)
            image = Image.open(image_path).convert("RGB")
            pixel_values = processor(images=image, return_tensors="pt").pixel_values
            generated_ids = model.generate(pixel_values)
            text = processor.batch_decode(generated_ids, skip_special_tokens=True)[0]
            return text.strip() if text else None

        # Try printed model first
        logger.info("Attempting TrOCR with printed model...")
        text = run_trocr(printed_dir)
        if text:
            logger.info("✅ TrOCR (printed) succeeded.")
            return text

        # Fallback to handwritten model
        logger.info("Attempting TrOCR with handwritten model...")
        text = run_trocr(handwritten_dir)
        if text:
            logger.info("✅ TrOCR (handwritten) succeeded.")
            return text

        logger.warning("❌ Both TrOCR models failed.")
        return None

    except Exception as e:
        logger.error(f"TrOCR extraction error: {e}")
        return None


# -------------------- MASTER FALLBACK FUNCTION -------------------- #
def extract_text_from_image_with_fallbacks(image_path, preferred_method="auto"):
    """
    Try Gemini OCR first (fast & online),
    then fallback to TrOCR (offline dual model),
    else return mock text.
    """
    try:
        preprocessed_path = os.path.splitext(image_path)[0] + "_preprocessed" + os.path.splitext(image_path)[1]
        preprocess_receipt_image(image_path, preprocessed_path)

        # 1️⃣ Try Gemini
        if preferred_method in ["auto", "gemini"]:
            logger.info("🧠 Trying OCR with Gemini 2.5 Flash...")
            text = extract_text_with_gemini(preprocessed_path)
            if text:
                return text, "Gemini"

        # 2️⃣ Fallback to TrOCR
        if preferred_method in ["auto", "trocr"]:
            logger.info("🧾 Trying OCR with TrOCR (offline dual models)...")
            text = extract_text_with_trocr(preprocessed_path)
            if text:
                return text, "TrOCR"

        # 3️⃣ Final fallback
        logger.warning("⚠️ All OCR methods failed — using mock fallback.")
        return "Fallback mock receipt text. Amount: Rs. 350.00, Date: 2023-05-01, Vendor: Default Store", "Mock"

    except Exception as e:
        logger.error(f"OCR fallback process error: {e}")
        return "Emergency fallback mock data.", "Error"
