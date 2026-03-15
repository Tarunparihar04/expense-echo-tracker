import os
import requests
from PIL import Image, ImageDraw, ImageFont
import io
import json

# Test script for OCR functionality
def create_test_image_with_hindi_text():
    """Create a test image with Hindi text for testing OCR"""
    # Create a white background image
    img = Image.new('RGB', (800, 400), color='white')
    d = ImageDraw.Draw(img)
    
    # Try to load a font that supports Hindi (this may not work depending on available fonts)
    try:
        font = ImageFont.truetype("arial.ttf", 32)
    except:
        # If no Hindi-compatible font is found, we'll just create an image without text
        print("Could not load font with Hindi support. Creating image without text.")
    
    # Add some mock receipt text
    hindi_text = [
        "भारतीय रसीद",
        "दिनांक: 25/03/2023",
        "राशि: ₹1,250.00",
        "वस्तु: किराना सामान",
        "दुकान: राम स्टोर"
    ]
    
    # Draw text on image
    y_position = 50
    for line in hindi_text:
        try:
            d.text((50, y_position), line, fill=(0, 0, 0), font=font)
        except:
            d.text((50, y_position), line, fill=(0, 0, 0))
        y_position += 50
    
    # Save the image
    test_image_path = "test_hindi_receipt.jpg"
    img.save(test_image_path)
    print(f"Created test image at {test_image_path}")
    return test_image_path

def test_upload_endpoint():
    """Test the upload endpoint with a Hindi receipt image"""
    # Create a test image
    test_image_path = create_test_image_with_hindi_text()
    
    # Test Flask app upload endpoint
    url = "http://127.0.0.1:5000/upload"
    
    with open(test_image_path, "rb") as f:
        files = {"receipt": (os.path.basename(test_image_path), f, "image/jpeg")}
        data = {"ocr_method": "auto"}
        
        try:
            response = requests.post(url, files=files, data=data)
            
            if response.status_code == 200:
                print("Upload successful!")
                return True
            else:
                print(f"Upload failed with status code: {response.status_code}")
                print(response.text)
                return False
        except Exception as e:
            print(f"Error making request: {str(e)}")
            return False

def test_api_query():
    """Test the chat API with a query in Hindi"""
    url = "http://127.0.0.1:5000/api/chat"
    
    queries = [
        "Show me all my transactions",
        "मेरे सभी लेनदेन दिखाएं"  # Hindi: Show all my transactions
    ]
    
    for query in queries:
        try:
            data = {"query": query}
            headers = {"Content-Type": "application/json"}
            
            response = requests.post(url, json=data, headers=headers)
            
            if response.status_code == 200:
                result = response.json()
                print(f"\nQuery: {query}")
                print(f"Answer: {result.get('answer', 'No answer provided')}")
                print(f"Found {len(result.get('transactions', []))} transactions")
                return True
            else:
                print(f"API query failed with status code: {response.status_code}")
                print(response.text)
                return False
        except Exception as e:
            print(f"Error making API request: {str(e)}")
            return False

if __name__ == "__main__":
    print("Testing OCR functionality with Hindi text")
    print("-----------------------------------------")
    
    # Test image upload
    print("\nTesting receipt upload with Hindi text:")
    test_upload_endpoint()
    
    # Test API query
    print("\nTesting chat API with Hindi query:")
    test_api_query() 