import os
import requests
import socket
from flask import Flask, request, jsonify, Response, render_template_string
from datetime import datetime, timezone
from PIL import Image
import io
import struct
import glob

app = Flask(__name__)

# --- Configuration ---
LOCAL_STORAGE_PATH = r"C:\g-jmk\My Drive\_Temp\_Arduino\esp32_downloads"
os.makedirs(LOCAL_STORAGE_PATH, exist_ok=True)
print(f"[{datetime.now()}] Using storage: {LOCAL_STORAGE_PATH}")

# Camera IDs from sani_flush_2.0
CAMERA_IDS = {
    'left01': '150deaa5',
    'left02': '5e80ed5f', 
    'right01': 'c4df83c4',
    'right02': '2ddb4fdb'
}



# --- Flask Route to Receive Uploads ---
@app.route('/upload', methods=['POST'])
def upload_image():
    camera_id = request.args.get('camera_id') or request.remote_addr.replace('.', '_')
    
    now = datetime.now(timezone.utc)
    timestamp_str = now.strftime("%y%m%d_%H-%M-%S")
    
    filename = f"{camera_id}_{timestamp_str}.jpg"
    filepath = os.path.join(LOCAL_STORAGE_PATH, filename)

    image_data = request.get_data()

    if not image_data:
        print(f"[{datetime.now()}] Error: No image data received from {request.remote_addr}")
        return "Error: No image data received", 400

    try:
        with open(filepath, 'wb') as f:
            f.write(image_data)
        print(f"[{datetime.now()}] Image saved locally: {filepath}")
    except Exception as e:
        print(f"[{datetime.now()}] Error saving image locally {filename}: {e}")
        return f"Error saving image locally: {e}", 500


    
    print(f"[{datetime.now()}] Image {filename} saved locally.")
    return f"Image {filename} saved locally!", 200

# --- Flask Route to Capture Image from ESP32-CAM ---
@app.route('/uploadSaniPhoto', methods=['POST'])
def upload_sani_photo():
    camera_id = request.args.get('camera_id')
    image_prefix = request.args.get('image_prefix', '')
    
    if not camera_id:
        return jsonify({"error": "camera_id parameter is required"}), 400
    
    capture_url = f"http://{camera_id}.duckdns.org/capture?flash=true"
    
    try:
        response = requests.get(capture_url, timeout=10)
        
        if response.status_code != 200:
            return jsonify({"error": f"Camera returned status {response.status_code}"}), 500
        
        now = datetime.now(timezone.utc)
        timestamp_str = now.strftime("%y%m%d_%H-%M-%S")
        filename = f"{image_prefix}_{timestamp_str}.jpg"
        filepath = os.path.join(LOCAL_STORAGE_PATH, filename)
        
        with open(filepath, 'wb') as f:
            f.write(response.content)
        
        return jsonify({
            "success": True,
            "message": f"Image captured from {camera_id}",
            "filename": filename
        }), 200
            
    except requests.exceptions.Timeout:
        return jsonify({"error": f"Timeout connecting to camera {camera_id}"}), 500
    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"Error connecting to camera: {str(e)}"}), 500
    except Exception as e:
        return jsonify({"error": f"Unexpected error: {str(e)}"}), 500


# --- Flask Route to Capture and Scale Image ---
@app.route('/capture', methods=['GET'])
def capture_image():
    camera_id = request.args.get('camera_id')
    scale_to = request.args.get('scale-to', 'width')
    width = int(request.args.get('width', 118))
    height = int(request.args.get('height', 60))
    
    if not camera_id:
        return jsonify({"error": "camera_id parameter is required"}), 400
    
    capture_url = f"http://{camera_id}.duckdns.org/capture?flash=true"
    
    try:
        response = requests.get(capture_url, timeout=10)
        
        if response.status_code != 200:
            return jsonify({"error": f"Camera returned status {response.status_code}"}), 500
        
        # Load and scale image
        img = Image.open(io.BytesIO(response.content))
        
        if scale_to == 'width':
            # Scale to match width, crop height if needed
            aspect_ratio = img.height / img.width
            new_height = int(width * aspect_ratio)
            img = img.resize((width, new_height), Image.Resampling.LANCZOS)
            if new_height > height:
                # Crop from center
                crop_y = (new_height - height) // 2
                img = img.crop((0, crop_y, width, crop_y + height))
            # Apply sharpening filter
            from PIL import ImageFilter
            img = img.filter(ImageFilter.UnsharpMask(radius=1, percent=120, threshold=3))
        else:
            # Scale to match height, crop width if needed
            aspect_ratio = img.width / img.height
            new_width = int(height * aspect_ratio)
            img = img.resize((new_width, height), Image.Resampling.LANCZOS)
            if new_width > width:
                # Crop from center
                crop_x = (new_width - width) // 2
                img = img.crop((crop_x, 0, crop_x + width, height))
        
        # Convert to RGB565 for pixel-by-pixel drawing
        img = img.convert('RGB')
        rgb565_data = bytearray()
        
        for y in range(img.height):
            for x in range(img.width):
                r, g, b = img.getpixel((x, y))
                # Convert to RGB565
                r565 = (r >> 3) << 11
                g565 = (g >> 2) << 5
                b565 = b >> 3
                pixel = r565 | g565 | b565
                rgb565_data.extend(struct.pack('>H', pixel))  # Big-endian
        
        return Response(rgb565_data, mimetype='application/octet-stream')
        
    except requests.exceptions.Timeout:
        return jsonify({"error": f"Timeout connecting to camera {camera_id}"}), 500
    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"Error connecting to camera: {str(e)}"}), 500
    except Exception as e:
        return jsonify({"error": f"Unexpected error: {str(e)}"}), 500

# --- Camera Proxy Endpoint ---
@app.route('/camera_proxy/<camera_id>')
def camera_proxy(camera_id):
    """Proxy camera images to avoid CORS issues"""
    capture_url = f"http://{camera_id}.duckdns.org/capture?flash=true"
    print(f"[{datetime.now()}] Fetching camera {camera_id} from {capture_url}")
    

    
    try:
        response = requests.get(capture_url, timeout=10)
        print(f"[{datetime.now()}] Camera {camera_id} response: {response.status_code}")
        
        if response.status_code == 200:
            print(f"[{datetime.now()}] Camera {camera_id} success - {len(response.content)} bytes")
            return Response(response.content, mimetype='image/jpeg')
        else:
            print(f"[{datetime.now()}] Camera {camera_id} failed with status {response.status_code}")
            return create_error_image(f"ERROR {response.status_code}")
    except requests.exceptions.Timeout:
        print(f"[{datetime.now()}] Camera {camera_id} timeout")
        return create_error_image("TIMEOUT")
    except requests.exceptions.ConnectionError as e:
        print(f"[{datetime.now()}] Camera {camera_id} connection error: {str(e)}")
        return create_error_image("OFFLINE")
    except Exception as e:
        print(f"[{datetime.now()}] Camera {camera_id} error: {str(e)}")
        return create_error_image("ERROR")

def create_error_image(message):
    """Create an error image with the given message"""
    error_svg = f'''<svg width="320" height="240" xmlns="http://www.w3.org/2000/svg">
        <rect width="100%" height="100%" fill="#ffcccc"/>
        <text x="50%" y="45%" font-family="Arial" font-size="16" fill="#cc0000" text-anchor="middle" dy=".3em">{message}</text>
        <text x="50%" y="55%" font-family="Arial" font-size="12" fill="#666" text-anchor="middle" dy=".3em">Click Refresh</text>
    </svg>'''
    return Response(error_svg, mimetype='image/svg+xml')

# --- Multi-Camera Stream Endpoint ---
@app.route('/cameras')
def multi_camera_stream():
    """Display all 4 camera captures with refresh buttons"""
    html = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Sani Flush Camera Captures</title>
        <style>
            body { font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }
            h1 { text-align: center; color: #333; }
            .camera-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; max-width: 1200px; margin: 0 auto; }
            .camera-box { background: white; border-radius: 8px; padding: 15px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
            .camera-title { font-weight: bold; margin-bottom: 10px; color: #007bff; }
            .camera-stream { width: 100%; height: 300px; border: 2px solid #ddd; border-radius: 4px; object-fit: cover; }
            .mode-select { margin: 0 10px; padding: 8px; border: 1px solid #ddd; border-radius: 4px; }
            .camera-info { margin-top: 10px; font-size: 12px; color: #666; }
            .camera-link { color: #007bff; text-decoration: none; font-weight: bold; }
            .camera-link:hover { text-decoration: underline; }
            @media (max-width: 768px) {
                .camera-grid { grid-template-columns: 1fr; }
                .camera-stream { height: 250px; }
                body { margin: 10px; }
            }
            .refresh-btn { padding: 8px 16px; margin: 10px 0; background: #28a745; color: white; border: none; border-radius: 4px; cursor: pointer; }
            .refresh-btn:hover { background: #218838; }
            .controls { text-align: center; margin: 20px 0; }
            .refresh-all { padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 16px; }
            .refresh-all:hover { background: #0056b3; }
        </style>
    </head>
    <body>
        <h1>Sani Flush Camera Captures</h1>
        <div class="controls">
            <select class="mode-select" id="modeSelect" onchange="switchMode()">
                <option value="capture">Capture Mode</option>
                <option value="stream">Stream Mode</option>
            </select>
            <button class="refresh-all" onclick="refreshAll()">🔄 Refresh All Cameras</button>
        </div>
        <div class="camera-grid">
            <div class="camera-box">
                <div class="camera-title">Left Camera 01</div>
                <img id="cam-left01" class="camera-stream" src="/camera_proxy/{{ camera_ids.left01 }}?t=1">
                <button class="refresh-btn" onclick="refreshCamera('left01')">🔄 Refresh</button>
                <div class="camera-info">ID: <a href="http://{{ camera_ids.left01 }}.duckdns.org" target="_blank" class="camera-link">{{ camera_ids.left01 }}</a></div>
            </div>
            <div class="camera-box">
                <div class="camera-title">Left Camera 02</div>
                <img id="cam-left02" class="camera-stream" src="/camera_proxy/{{ camera_ids.left02 }}?t=2">
                <button class="refresh-btn" onclick="refreshCamera('left02')">🔄 Refresh</button>
                <div class="camera-info">ID: <a href="http://{{ camera_ids.left02 }}.duckdns.org" target="_blank" class="camera-link">{{ camera_ids.left02 }}</a></div>
            </div>
            <div class="camera-box">
                <div class="camera-title">Right Camera 01</div>
                <img id="cam-right01" class="camera-stream" src="/camera_proxy/{{ camera_ids.right01 }}?t=3">
                <button class="refresh-btn" onclick="refreshCamera('right01')">🔄 Refresh</button>
                <div class="camera-info">ID: <a href="http://{{ camera_ids.right01 }}.duckdns.org" target="_blank" class="camera-link">{{ camera_ids.right01 }}</a></div>
            </div>
            <div class="camera-box">
                <div class="camera-title">Right Camera 02</div>
                <img id="cam-right02" class="camera-stream" src="/camera_proxy/{{ camera_ids.right02 }}?t=4">
                <button class="refresh-btn" onclick="refreshCamera('right02')">🔄 Refresh</button>
                <div class="camera-info">ID: <a href="http://{{ camera_ids.right02 }}.duckdns.org" target="_blank" class="camera-link">{{ camera_ids.right02 }}</a></div>
            </div>
        </div>
        <script>
            const cameraIds = {
                'left01': '{{ camera_ids.left01 }}',
                'left02': '{{ camera_ids.left02 }}',
                'right01': '{{ camera_ids.right01 }}',
                'right02': '{{ camera_ids.right02 }}'
            };
            
            let currentMode = 'capture';
            
            function switchMode() {
                currentMode = document.getElementById('modeSelect').value;
                refreshAll();
            }
            
            function refreshCamera(camId) {
                const img = document.getElementById('cam-' + camId);
                const timestamp = Date.now();
                if (currentMode === 'stream') {
                    img.src = `http://${cameraIds[camId]}.duckdns.org/stream_raw?t=${timestamp}`;
                } else {
                    img.src = `/camera_proxy/${cameraIds[camId]}?t=${timestamp}`;
                }
            }
            
            function refreshAll() {
                Object.keys(cameraIds).forEach(camId => {
                    setTimeout(() => refreshCamera(camId), Math.random() * 1000);
                });
            }
        </script>
    </body>
    </html>
    """
    return render_template_string(html, camera_ids=CAMERA_IDS)

# --- Image Navigation Endpoint ---
@app.route('/images')
def image_navigator():
    """Navigate through saved images"""
    # Get all image files
    image_files = sorted(glob.glob(os.path.join(LOCAL_STORAGE_PATH, '*.jpg')))
    image_names = [os.path.basename(f) for f in image_files]
    
    current_index = int(request.args.get('index', 0))
    if current_index >= len(image_names):
        current_index = 0
    elif current_index < 0:
        current_index = len(image_names) - 1
    
    html = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Image Navigator</title>
        <style>
            body { font-family: Arial, sans-serif; margin: 0; padding: 20px; background: #f5f5f5; text-align: center; }
            .container { max-width: 800px; margin: 0 auto; background: white; border-radius: 8px; padding: 20px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
            .image-display { margin: 20px 0; }
            .current-image { max-width: 100%; max-height: 500px; border: 2px solid #007bff; border-radius: 4px; }
            .navigation { margin: 20px 0; }
            .nav-btn { padding: 10px 20px; margin: 0 10px; background: #007bff; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 16px; }
            .nav-btn:hover { background: #0056b3; }
            .nav-btn:disabled { background: #ccc; cursor: not-allowed; }
            .image-info { margin: 10px 0; color: #666; }
            .image-count { font-weight: bold; color: #333; }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>Image Navigator</h1>
            {% if image_names %}
                <div class="image-count">Image {{ current_index + 1 }} of {{ image_names|length }}</div>
                <div class="image-info">{{ current_image }}</div>
                <div class="image-display">
                    <img class="current-image" src="/image/{{ current_image }}" alt="{{ current_image }}">
                </div>
                <div class="navigation">
                    <button class="nav-btn" onclick="navigate({{ current_index - 1 }})" {{ 'disabled' if current_index == 0 else '' }}>← Previous</button>
                    <button class="nav-btn" onclick="navigate({{ current_index + 1 }})" {{ 'disabled' if current_index == image_names|length - 1 else '' }}>Next →</button>
                </div>
            {% else %}
                <p>No images found in the directory.</p>
            {% endif %}
        </div>
        
        <script>
            function navigate(index) {
                window.location.href = '/images?index=' + index;
            }
            
            // Keyboard navigation
            document.addEventListener('keydown', function(e) {
                if (e.key === 'ArrowLeft') navigate({{ current_index - 1 }});
                if (e.key === 'ArrowRight') navigate({{ current_index + 1 }});
            });
        </script>
    </body>
    </html>
    """
    
    current_image = image_names[current_index] if image_names else None
    return render_template_string(html, 
                                image_names=image_names, 
                                current_index=current_index, 
                                current_image=current_image)

# --- Serve Individual Images ---
@app.route('/image/<filename>')
def serve_image(filename):
    """Serve individual image files"""
    filepath = os.path.join(LOCAL_STORAGE_PATH, filename)
    if os.path.exists(filepath):
        with open(filepath, 'rb') as f:
            return Response(f.read(), mimetype='image/jpeg')
    return "Image not found", 404

def get_local_ip():
    """Get the local IP address"""
    try:
        # Connect to a remote address to determine local IP
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# --- Server Startup ---
if __name__ == '__main__':
    local_ip = get_local_ip()
    print(f"[{datetime.now()}] Flask server starting on http://0.0.0.0:5000")
    print(f"[{datetime.now()}] Access server at: http://{local_ip}:5000")
    print(f"[{datetime.now()}] Camera interface: http://{local_ip}:5000/cameras")
    print(f"[{datetime.now()}] Local images will be stored in: {LOCAL_STORAGE_PATH}")
    print("\n=== AVAILABLE ENDPOINTS ===")
    print("POST /upload - Upload image data directly")
    print("POST /uploadSaniPhoto - Capture from ESP32-CAM via DuckDNS")
    print("GET  /capture - Capture and scale image to RGB565 format")
    print("GET  /camera_proxy/<camera_id> - Proxy camera images")
    print("GET  /cameras - Multi-camera web interface")
    print("GET  /images - Navigate saved images")
    print("GET  /image/<filename> - Serve individual image files")
    print("\n=== CAMERA IDS ===")
    for name, cam_id in CAMERA_IDS.items():
        print(f"{name}: {cam_id}")
    print("\n=== USAGE EXAMPLES ===")
    print(f"Camera capture: POST http://{local_ip}:5000/uploadSaniPhoto?camera_id=150deaa5")
    print(f"View cameras: http://{local_ip}:5000/cameras")
    print(f"View images: http://{local_ip}:5000/images")
    print("================================\n")
    app.run(host='0.0.0.0', port=5000, debug=True)