import os
import requests
import logging
from pathlib import Path

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def test_upload_receipt():
    """Test uploading a receipt to the Flask app"""
    
    logger.info("Starting upload test...")
    
    # Find a receipt image to upload
    uploads_dir = Path(os.path.dirname(os.path.abspath(__file__))) / 'uploads'
    test_images = list(uploads_dir.glob('*.jpg'))
    
    if not test_images:
        logger.error("No test images found in uploads directory")
        return False
    
    test_image = test_images[0]
    logger.info(f"Using test image: {test_image}")
    
    # Create a multipart form with the image
    url = "http://127.0.0.1:5000/upload"
    files = {
        'receipt': (test_image.name, open(test_image, 'rb'), 'image/jpeg')
    }
    data = {
        'ocr_method': 'auto'
    }
    
    try:
        # Send the request
        logger.info(f"Uploading to {url}")
        response = requests.post(url, files=files, data=data, allow_redirects=False)
        
        # Check the response
        if response.status_code == 302:  # Expected redirect to /transactions
            logger.info(f"✅ Upload successful with redirect: {response.status_code}")
            # Follow the redirect to check transactions
            transactions_url = "http://127.0.0.1:5000/transactions"
            transactions_response = requests.get(transactions_url)
            logger.info(f"Transactions page status: {transactions_response.status_code}")
            
            # Check if the transaction page contains our data
            if "Receipt processed and transaction saved successfully" in transactions_response.text:
                logger.info("✅ Transaction saved successfully message found!")
            elif "transaction" in transactions_response.text.lower():
                logger.info("✅ Transaction data appears to be present on the page")
            else:
                logger.warning("⚠️ Transaction data might not be on the page")
                
            return True
        else:
            logger.error(f"❌ Upload failed with status code: {response.status_code}")
            logger.error(response.text[:500])  # Show part of the response
            return False
    except Exception as e:
        logger.error(f"❌ Error during upload test: {e}")
        return False
    finally:
        # Close the file
        try:
            files['receipt'][1].close()
        except:
            pass

if __name__ == "__main__":
    try:
        print("\n==== Testing OCR Receipt Upload ====\n")
        result = test_upload_receipt()
        print(f"\nUpload test {'passed' if result else 'failed'}\n")
    except Exception as e:
        print(f"Test failed with error: {e}")
    finally:
        print("==== Test Complete ====\n") 