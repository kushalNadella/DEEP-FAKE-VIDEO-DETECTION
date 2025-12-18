from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import cv2
import torch
import timm
import numpy as np
from transformers import CLIPProcessor, CLIPModel
import joblib

app = Flask(__name__)
CORS(app)  # Enable CORS for all routes

# Initialize models and scaler
device = "cpu"  # Change to "cuda" if GPU is available
xception_model = timm.create_model("xception", pretrained=True, num_classes=1000).eval().to(device)
clip_model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32").to(device)
clip_processor = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
clf = joblib.load("deepfake_clf.pkl")
scaler = joblib.load("deepfake_scaler.pkl")

# Function to extract features from a video
def extract_features(video_path, max_frames=10):
    cap = cv2.VideoCapture(video_path)
    frame_features = []
    count = 0
    
    while cap.isOpened() and count < max_frames:
        ret, frame = cap.read()
        if not ret:
            break
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        frame_resized = cv2.resize(frame_rgb, (224, 224))
        img_tensor = torch.tensor(frame_resized).permute(2, 0, 1).unsqueeze(0).float().to(device) / 255.0
        
        # Xception features
        with torch.no_grad():
            x_feat = xception_model.forward_features(img_tensor)
            x_feat = torch.mean(x_feat, dim=[2, 3]).cpu().numpy().flatten()
        
        # CLIP features
        c_inputs = clip_processor(images=frame_resized, return_tensors="pt").to(device)
        with torch.no_grad():
            c_feat = clip_model.get_image_features(**c_inputs).cpu().numpy().flatten()
        
        feat = np.concatenate([x_feat, c_feat])
        frame_features.append(feat)
        count += 1
    
    cap.release()
    
    if not frame_features:
        return None
    return np.mean(frame_features, axis=0)

@app.route('/predict', methods=['POST'])
def predict():
    # Check if a video file is provided
    if 'video' not in request.files:
        return jsonify({"error": "No video provided"}), 400
    
    video = request.files['video']
    # Validate file extension
    if not video.filename.lower().endswith(('.mp4', '.mov', '.avi')):
        return jsonify({"error": "Unsupported video format. Use .mp4, .mov, or .avi"}), 400
    
    # Save the video temporarily
    video_path = os.path.join("temp_videos", video.filename)
    os.makedirs("temp_videos", exist_ok=True)
    video.save(video_path)
    
    try:
        # Extract features
        features = extract_features(video_path)
        if features is None:
            return jsonify({"error": "Failed to extract features from video"}), 400
        
        # Scale and predict
        features_scaled = scaler.transform([features])
        pred = clf.predict(features_scaled)[0]
        proba = clf.predict_proba(features_scaled)[0]
        label = "FAKE" if pred == 1 else "REAL"
        confidence = proba[1] if label == "FAKE" else proba[0]
        
        # Clean up temporary file
        os.remove(video_path)
        
        return jsonify({"label": label, "confidence": float(confidence)})
    
    except Exception as e:
        # Clean up in case of error
        if os.path.exists(video_path):
            os.remove(video_path)
        return jsonify({"error": f"Processing error: {str(e)}"}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
