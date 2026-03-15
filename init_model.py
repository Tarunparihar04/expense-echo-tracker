import os
import logging
from transformers import TrOCRProcessor, VisionEncoderDecoderModel
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

def download_trocr_model(model_name, save_dir):
    """Helper function to download and save a TrOCR model."""
    try:
        logger.info(f"⬇️ Downloading TrOCR model: {model_name}")
        processor = TrOCRProcessor.from_pretrained(model_name)
        model = VisionEncoderDecoderModel.from_pretrained(model_name)

        os.makedirs(save_dir, exist_ok=True)
        processor.save_pretrained(os.path.join(save_dir, "processor"))
        model.save_pretrained(os.path.join(save_dir, "model"))

        logger.info(f"✅ Saved {model_name} successfully to {save_dir}")
    except Exception as e:
        logger.error(f"❌ Error downloading {model_name}: {e}")

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    models_dir = os.path.join(script_dir, "models")

    printed_dir = os.path.join(models_dir, "printed")
    handwritten_dir = os.path.join(models_dir, "handwritten")

    logger.info("📦 Initializing TrOCR models...")

    # Download both models
    download_trocr_model("microsoft/trocr-large-printed", printed_dir)
    download_trocr_model("microsoft/trocr-base-handwritten", handwritten_dir)

    logger.info("✅ All TrOCR models downloaded and ready!")

if __name__ == "__main__":
    main()
