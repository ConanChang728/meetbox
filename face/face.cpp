// MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
// with an additional permission under section 7 for NVIDIA's libraries: see NOTICE
// Faces in a picture, on the DLA only. TCP on 127.0.0.1: 480 x 288 x 3 bytes (BGR) in, one line of JSON out.
// Nothing is kept: no picture, no face data, only boxes go back. It finds faces, it does not know whose they are.
#include <arpa/inet.h>
#include <cudla.h>
#include <cuda_runtime.h>
#include <sys/socket.h>
#include <unistd.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#define OK(x) do { auto r = (x); if (r) { fprintf(stderr, "%s: %d\n", #x, (int)r); exit(1); } } while (0)
const int W = 480, H = 288;
struct Box { float s, x, y, w, h; };
static float sig(float v) { return 1 / (1 + std::exp(-v)); }
static float over(const Box& a, const Box& b) {
    float w = std::min(a.x + a.w, b.x + b.w) - std::max(a.x, b.x), h = std::min(a.y + a.h, b.y + b.h) - std::max(a.y, b.y);
    if (w <= 0 || h <= 0) return 0;
    return w * h / (a.w * a.h + b.w * b.h - w * h);
}
static bool all(int s, unsigned char* p, size_t n) { while (n) { ssize_t k = recv(s, p, n, 0); if (k <= 0) return false; p += k; n -= k; } return true; }

int main(int argc, char** argv) {
    const int port = argc > 2 ? atoi(argv[2]) : 8093; const float least = argc > 3 ? atof(argv[3]) : .4f;
    std::ifstream f(argv[1], std::ios::binary); std::vector<uint8_t> file((std::istreambuf_iterator<char>(f)), {});
    if (file.empty()) { fprintf(stderr, "no model\n"); return 1; }
    OK(cudaSetDeviceFlags(cudaDeviceScheduleBlockingSync)); OK(cudaSetDevice(0));  // only for the memory both can see; nothing is calculated on it
    cudaStream_t st; OK(cudaStreamCreate(&st));
    cudlaDevHandle dev; cudlaModule mod; OK(cudlaCreateDevice(0, &dev, CUDLA_CUDA_DLA)); OK(cudlaModuleLoadFromMemory(dev, file.data(), file.size(), &mod, 0));
    cudlaModuleAttribute a; OK(cudlaModuleGetAttributes(mod, CUDLA_NUM_OUTPUT_TENSORS, &a)); const int no = a.numOutputTensors;
    std::vector<cudlaModuleTensorDescriptor> di(1), d(no);
    a.inputTensorDesc = di.data(); OK(cudlaModuleGetAttributes(mod, CUDLA_INPUT_TENSOR_DESCRIPTORS, &a));
    a.outputTensorDesc = d.data(); OK(cudlaModuleGetAttributes(mod, CUDLA_OUTPUT_TENSOR_DESCRIPTORS, &a));
    if (di[0].w != W || di[0].h != H || no != 3) { fprintf(stderr, "another model\n"); return 1; }
    auto room = [&](size_t n, void** g, uint64_t** p) { OK(cudaMalloc(g, n)); OK(cudaMemset(*g, 0, n)); OK(cudlaMemRegister(dev, (uint64_t*)*g, n, p, 0)); };
    void *gi, *go[3]; uint64_t *pi, *po[3]; std::vector<uint8_t> in(di[0].size), out[3];
    room(di[0].size, &gi, &pi); for (int i = 0; i < no; i++) { room(d[i].size, &go[i], &po[i]); out[i].resize(d[i].size); }
    const uint64_t* ins[1] = {pi}; cudlaTask t{}; t.moduleHandle = mod; t.numInputTensors = 1; t.inputTensor = ins; t.numOutputTensors = no; t.outputTensor = po;

    int l = socket(AF_INET, SOCK_STREAM, 0), one = 1; setsockopt(l, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    sockaddr_in ad{}; ad.sin_family = AF_INET; ad.sin_port = htons(port); ad.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(l, (sockaddr*)&ad, sizeof ad) || listen(l, 4)) { perror("port"); return 1; }
    printf("Faces: ready on port %d, DLA only\n", port); fflush(stdout);
    std::mutex one_picture;
    auto serve = [&](int s) {
        std::vector<unsigned char> pic(W * H * 3);
        timeval tv{30, 0}; setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        while (all(s, pic.data(), pic.size())) {
            std::unique_lock<std::mutex> lock(one_picture);
            auto t0 = std::chrono::steady_clock::now();
            for (int y = 0; y < H; y++) { auto* q = (__fp16*)(in.data() + y * di[0].stride[1]); auto* p = &pic[y * W * 3]; for (int x = 0; x < W; x++, q += 4, p += 3) { q[0] = p[0]; q[1] = p[1]; q[2] = p[2]; q[3] = 0; } }
            auto t1 = std::chrono::steady_clock::now();
            OK(cudaMemcpyAsync(gi, in.data(), in.size(), cudaMemcpyHostToDevice, st));
            OK(cudlaSubmitTask(dev, &t, 1, st, 0));
            for (int i = 0; i < no; i++) OK(cudaMemcpyAsync(out[i].data(), go[i], out[i].size(), cudaMemcpyDeviceToHost, st));
            OK(cudaStreamSynchronize(st)); OK(cudlaGetLastError(dev)); auto t2 = std::chrono::steady_clock::now();
            std::vector<Box> b, r;
            for (int i = 0; i < no; i++) for (int y = 0, k = W / d[i].w; y < (int)d[i].h; y++) for (int x = 0; x < (int)d[i].w; x++) {
                auto* q = (const __fp16*)(out[i].data() + y * d[i].stride[1]) + x * 16;  // face?, object?, box 4, eyes nose mouth 10
                float v = std::sqrt(sig(q[0]) * sig(q[1])); if (!(v >= least)) continue;
                float w = std::exp((float)q[4]) * k, h = std::exp((float)q[5]) * k; b.push_back({v, (x + q[2]) * k - w / 2, (y + q[3]) * k - h / 2, w, h});
            }
            std::sort(b.begin(), b.end(), [](const Box& p, const Box& q) { return p.s > q.s; });
            for (auto& x : b) if (r.size() < 50 && std::none_of(r.begin(), r.end(), [&](const Box& y) { return over(x, y) > .3f; })) r.push_back(x);
            char z[120]; std::string j = "{\"faces\":["; for (size_t i = 0; i < r.size(); i++) { snprintf(z, sizeof z, "%s[%.3f,%.1f,%.1f,%.1f,%.1f]", i ? "," : "", r[i].s, r[i].x, r[i].y, r[i].w, r[i].h); j += z; }
            snprintf(z, sizeof z, "],\"ms\":%.1f,\"dla\":%.2f}\n", std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count(), std::chrono::duration<double, std::milli>(t2 - t1).count()); j += z; lock.unlock();  // dla: the time the DLA worked
            if (send(s, j.data(), j.size(), MSG_NOSIGNAL) < 0) break;
        }
        close(s);
    };
    for (;;) { int s = accept(l, 0, 0); if (s >= 0) std::thread(serve, s).detach(); }
}
