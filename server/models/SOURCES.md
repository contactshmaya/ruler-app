# Model files (T-039b)

Files here are shipped in the engine image (`server/` is copied whole by `server/Dockerfile`). Each one is checked
against the SHA-256 below by the code that loads it; a file that does not match is refused (fail closed).

## face_detection_yunet_2023mar.onnx

- What: YuNet face detector, used by `cloud/privacy_blur.py` (`cv2.FaceDetectorYN`, part of the pinned
  opencv-contrib-python-headless; no new package) to blur faces before a photo goes to the auto-map provider.
- Source: official OpenCV model zoo, https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet
  (file `models/face_detection_yunet/face_detection_yunet_2023mar.onnx`, upstream commit dated 2023-06-06).
- Licence: MIT (Shiqi Yu), as stated in the model's folder in opencv_zoo.
- Downloaded: 2026-12-22 by the CTO session; copied unchanged.
- Size: 232,589 bytes.
- SHA-256: 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
  (pinned as `YUNET_SHA256` in `server/cloud/privacy_blur.py`; `tests/test_face_blur_t039b.py` checks both match).
- Changes: none.
