# Model files (T-039b, T-039c)

Files here are shipped in the engine image (`server/` is copied whole by `server/Dockerfile`). Each one is checked
against the SHA-256 below by the code that loads it; a file that does not match is refused (fail closed).

## face_detection_yunet_2023mar.onnx

- What: YuNet face detector, used by `cloud/privacy_blur.py` (`cv2.FaceDetectorYN`, part of the pinned
  opencv-contrib-python-headless; no new package) to blur faces before a photo goes to the auto-map provider.
- Source: official OpenCV model zoo, https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet
  (file `models/face_detection_yunet/face_detection_yunet_2023mar.onnx`, upstream commit dated 2023-06-06).
- Licence: MIT (Shiqi Yu), as stated in the model's folder in opencv_zoo.
  Full text: `LICENSE-face_detection_yunet.txt` (copied from opencv_zoo `models/face_detection_yunet/LICENSE`, 2026-12-22).
- Downloaded: 2026-12-22 by the CTO session; copied unchanged.
- Size: 232,589 bytes.
- SHA-256: 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
  (pinned as `YUNET_SHA256` in `server/cloud/privacy_blur.py`; `tests/test_face_blur_t039b.py` checks both match).
- Changes: none.

## object_detection_yolox_2022nov.onnx

- What: YOLOX-S object detector (COCO, 80 classes; only class 0 "person" is used), fp32, used by
  `cloud/privacy_blur.py` (`cv2.dnn.readNetFromONNX`, part of the pinned opencv-contrib-python-headless; no new
  package) to blur whole people, also those with no visible face, before a photo goes to the auto-map provider (T-039c).
- Source: official OpenCV model zoo, https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_yolox
  (file `models/object_detection_yolox/object_detection_yolox_2022nov.onnx`, added by upstream commit
  `0b263e423d012606b83d1f81238d11c177da2b9c`, 2022-11-13, PR #104). The Git-LFS pointer on `main` gives
  `oid sha256:c5c2d13e…998063`, `size 35858002`, equal to the file here (checked 2026-12-22).
- Licence: Apache-2.0 (`LICENSE` file in the model's folder in opencv_zoo).
  Full text: `LICENSE-object_detection_yolox.txt` (copied from opencv_zoo `models/object_detection_yolox/LICENSE`, 2026-12-22).
- Downloaded: 2026-12-22 by the CTO session; copied unchanged.
- Size: 35,858,002 bytes.
- SHA-256: c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063
  (pinned as `YOLOX_SHA256` in `server/cloud/privacy_blur.py`; `tests/test_person_blur_t039c.py` checks both match).
- Changes: none.
