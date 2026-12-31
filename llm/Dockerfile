# llama.cpp v1.2.0 for the box's graphics chip: one image for speech to text and for translation.
FROM nvcr.io/nvidia/l4t-jetpack:r36.4.0@sha256:34ccf0f3b63c6da9eee45f2e79de9bf7fdf3beda9abfd72bbf285ae9d40bb673 AS build
RUN apt-get update && apt-get install -y --no-install-recommends cmake ninja-build git && rm -rf /var/lib/apt/lists/*
ADD https://github.com/ggml-org/llama.cpp.git#7b923e60af99239b876f33c192b736623ab573cf /src
WORKDIR /src
# 87 = Orin
RUN cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=87 -DBUILD_SHARED_LIBS=OFF \
    -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_APP=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_OPENSSL=OFF \
 && cmake --build build -j7 --target llama-server llama-bench
FROM nvcr.io/nvidia/l4t-jetpack:r36.4.0@sha256:34ccf0f3b63c6da9eee45f2e79de9bf7fdf3beda9abfd72bbf285ae9d40bb673
COPY --from=build /src/build/bin/llama-server /src/build/bin/llama-bench /usr/local/bin/
ENTRYPOINT ["llama-server"]
