import os
import argparse
import logging
import torch
from transformers import TrOCRProcessor, VisionEncoderDecoderModel, Seq2SeqTrainer, Seq2SeqTrainingArguments
from model_utils import save_model_to_folder, load_model_from_folder
from datasets import load_dataset, Dataset
from PIL import Image
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

def preprocess_dataset(dataset_path, processor):
    """
    Preprocess a dataset of receipt images and their transcriptions
    
    Args:
        dataset_path: Path to the dataset directory containing images and annotations
        processor: TrOCR processor for tokenization
        
    Returns:
        Dataset: Processed dataset ready for fine-tuning
    """
    logger.info(f"Preprocessing dataset from {dataset_path}")
    
    # This is a placeholder for actual dataset loading logic
    # In a real implementation, you would load your receipt images and their transcriptions
    # For example:
    
    # def load_receipt_examples():
    #     images = []
    #     texts = []
    #     for img_file in os.listdir(os.path.join(dataset_path, 'images')):
    #         if img_file.endswith('.jpg') or img_file.endswith('.png'):
    #             img_path = os.path.join(dataset_path, 'images', img_file)
    #             txt_path = os.path.join(dataset_path, 'annotations', img_file.replace('.jpg', '.txt').replace('.png', '.txt'))
    #             
    #             if os.path.exists(txt_path):
    #                 images.append(Image.open(img_path).convert("RGB"))
    #                 with open(txt_path, 'r', encoding='utf-8') as f:
    #                     texts.append(f.read().strip())
    #     return {"image": images, "text": texts}
    # 
    # receipt_dataset = Dataset.from_dict(load_receipt_examples())
    
    # For demonstration purposes, we'll create a tiny dummy dataset
    dummy_dataset = Dataset.from_dict({
        "image": [Image.new('RGB', (100, 100), color='white') for _ in range(2)],
        "text": ["Sample receipt text 1", "Sample receipt text 2"]
    })
    
    # Preprocess the dataset
    def preprocess_data(examples):
        pixel_values = processor(examples["image"], return_tensors="pt").pixel_values
        labels = processor.tokenizer(examples["text"], padding="max_length", max_length=64).input_ids
        return {"pixel_values": pixel_values, "labels": labels}
    
    processed_dataset = dummy_dataset.map(preprocess_data, batched=True)
    return processed_dataset

def fine_tune_model(base_model_name, dataset_path, output_dir, epochs=3, batch_size=4):
    """
    Fine-tune a TrOCR model on receipt data
    
    Args:
        base_model_name: Name of the base model to fine-tune
        dataset_path: Path to the dataset directory
        output_dir: Directory to save the fine-tuned model
        epochs: Number of training epochs
        batch_size: Training batch size
    """
    logger.info(f"Loading base model: {base_model_name}")
    
    # Load model and processor
    processor = TrOCRProcessor.from_pretrained(base_model_name)
    model = VisionEncoderDecoderModel.from_pretrained(base_model_name)
    
    # Preprocess dataset
    train_dataset = preprocess_dataset(dataset_path, processor)
    
    # Define training arguments
    training_args = Seq2SeqTrainingArguments(
        output_dir=output_dir,
        per_device_train_batch_size=batch_size,
        num_train_epochs=epochs,
        save_steps=100,
        logging_steps=20,
        learning_rate=5e-5,
        weight_decay=0.01,
        predict_with_generate=True,
        fp16=torch.cuda.is_available(),  # Use mixed precision if GPU available
    )
    
    # Create trainer
    trainer = Seq2SeqTrainer(
        model=model,
        args=training_args,
        train_dataset=train_dataset,
        tokenizer=processor.tokenizer,
    )
    
    # Train the model
    logger.info("Starting fine-tuning process")
    trainer.train()
    
    # Save the fine-tuned model
    logger.info(f"Saving fine-tuned model to {output_dir}")
    model.save_pretrained(output_dir)
    processor.save_pretrained(output_dir)
    
    # Also save to the models directory for the application to use
    script_dir = os.path.dirname(os.path.abspath(__file__))
    model_folder = os.path.join(script_dir, 'models')
    save_model_to_folder(model, processor, model_folder)
    
    logger.info("Fine-tuning completed successfully!")

def main():
    parser = argparse.ArgumentParser(description='Fine-tune TrOCR model for receipt scanning')
    parser.add_argument('--base_model', type=str, default='microsoft/trocr-base-handwritten',
                        help='Base model to fine-tune')
    parser.add_argument('--dataset_path', type=str, required=True,
                        help='Path to the dataset directory containing receipt images and annotations')
    parser.add_argument('--output_dir', type=str, default='./fine_tuned_model',
                        help='Directory to save the fine-tuned model')
    parser.add_argument('--epochs', type=int, default=3,
                        help='Number of training epochs')
    parser.add_argument('--batch_size', type=int, default=4,
                        help='Training batch size')
    args = parser.parse_args()
    
    # Create output directory if it doesn't exist
    if not os.path.exists(args.output_dir):
        os.makedirs(args.output_dir)
    
    # Fine-tune the model
    fine_tune_model(
        args.base_model,
        args.dataset_path,
        args.output_dir,
        args.epochs,
        args.batch_size
    )

if __name__ == "__main__":
    main()