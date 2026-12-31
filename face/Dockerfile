# Face detection on the DLA. YuNet, MIT licence, https://huggingface.co/opencv/face_detection_yunet
FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254 AS model
RUN pip install --no-cache-dir onnx==1.17.0 numpy==2.4.6 protobuf==7.37.1
ADD --checksum=sha256:8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4 https://huggingface.co/opencv/face_detection_yunet/resolve/3cc26e7f1014a5ee5d74a42acee58bafc9d0a310/face_detection_yunet_2023mar.onnx /in.onnx
COPY cut.py /
RUN python /cut.py /in.onnx /yunet.onnx
FROM nvcr.io/nvidia/l4t-jetpack:r36.4.0@sha256:34ccf0f3b63c6da9eee45f2e79de9bf7fdf3beda9abfd72bbf285ae9d40bb673 AS build
COPY face.cpp /
RUN g++ -O2 -std=c++17 -march=armv8.2-a+fp16 -Wall -o /face /face.cpp -I/usr/local/cuda-12.6/targets/aarch64-linux/include -L/usr/local/cuda-12.6/targets/aarch64-linux/lib -lcudart_static -lcudla -ldl -lrt -lpthread -Wl,--allow-shlib-undefined
FROM nvcr.io/nvidia/l4t-jetpack:r36.4.0@sha256:34ccf0f3b63c6da9eee45f2e79de9bf7fdf3beda9abfd72bbf285ae9d40bb673
COPY --from=model /yunet.onnx /srv/
COPY --from=build /face /srv/
COPY build.py start.sh /srv/
ENTRYPOINT ["sh", "/srv/start.sh"]
