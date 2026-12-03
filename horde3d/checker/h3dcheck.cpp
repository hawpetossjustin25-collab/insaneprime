// h3dcheck: loads one Horde3D scene with the official engine, renders it from a camera that frames it, saves a
// screenshot and prints one JSON line about what it saw. InsanePrime runs it as an extra model checker.
//
//   h3dcheck --content "<dir>|<dir>" --scene models/x/x.scene.xml --out shot.tga [--width 640] [--height 360]
//
// Exit codes: 0 the scene loaded and drew, 1 it loaded badly or drew nothing, 2 no OpenGL window or engine.
#include <Horde3D.h>
#include <Horde3DUtils.h>
#include <GLFW/glfw3.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <string>
#include <vector>

namespace {

std::string esc(const std::string &s) {
    std::string o;
    for (char c : s) {
        if (c == '"' || c == '\\') { o += '\\'; o += c; }
        else if (c == '\n') o += "\\n";
        else if (static_cast<unsigned char>(c) < 0x20) o += ' ';
        else o += c;
    }
    return o;
}

struct Report {
    std::string device = "none";
    std::vector<std::string> errors, warnings;
    bool loaded = false;
    float mn[3] = {0, 0, 0}, mx[3] = {0, 0, 0};
    double coverage = 0, brightness = 0;  // share of pixels that aren't background; their mean brightness
    int colors = 0, width = 0, height = 0;
    std::string shot;
};

void drain(Report &r) {
    int level = 0;
    float t = 0;
    for (const char *m = h3dGetMessage(&level, &t); m && *m; m = h3dGetMessage(&level, &t)) {
        if (level == 1) r.errors.push_back(m);
        else if (level == 2) r.warnings.push_back(m);
    }
}

void list(std::FILE *f, const char *name, const std::vector<std::string> &v) {
    std::fprintf(f, "\"%s\":[", name);
    for (size_t i = 0; i < v.size() && i < 40; ++i) std::fprintf(f, "%s\"%s\"", i ? "," : "", esc(v[i]).c_str());
    std::fprintf(f, "]");
}

int finish(const Report &r, bool ok, int code, const char *why) {
    std::printf("{\"ok\":%s,\"why\":\"%s\",\"device\":\"%s\",\"loaded\":%s,", ok ? "true" : "false", esc(why).c_str(),
                r.device.c_str(), r.loaded ? "true" : "false");
    std::printf("\"aabb\":[[%g,%g,%g],[%g,%g,%g]],", r.mn[0], r.mn[1], r.mn[2], r.mx[0], r.mx[1], r.mx[2]);
    std::printf("\"size\":[%g,%g,%g],", r.mx[0] - r.mn[0], r.mx[1] - r.mn[1], r.mx[2] - r.mn[2]);
    std::printf("\"coverage\":%.4f,\"brightness\":%.4f,\"colors\":%d,\"width\":%d,\"height\":%d,", r.coverage,
                r.brightness, r.colors, r.width, r.height);
    std::printf("\"screenshot\":\"%s\",", esc(r.shot).c_str());
    list(stdout, "errors", r.errors);
    std::printf(",");
    list(stdout, "warnings", r.warnings);
    std::printf("}\n");
    std::fflush(stdout);
    return code;
}

GLFWwindow *open_window(int w, int h, bool gl4, H3DRenderDevice::List &dev, std::string &name) {
    if (gl4) {
        glfwDefaultWindowHints();
        glfwWindowHint(GLFW_VISIBLE, GLFW_FALSE);
        glfwWindowHint(GLFW_DEPTH_BITS, 24);
        glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR, 4);
        glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR, 3);
        glfwWindowHint(GLFW_OPENGL_PROFILE, GLFW_OPENGL_CORE_PROFILE);
        if (GLFWwindow *win = glfwCreateWindow(w, h, "h3dcheck", nullptr, nullptr)) {
            dev = H3DRenderDevice::OpenGL4;
            name = "OpenGL4";
            return win;
        }
    }
    glfwDefaultWindowHints();
    glfwWindowHint(GLFW_VISIBLE, GLFW_FALSE);
    glfwWindowHint(GLFW_DEPTH_BITS, 24);
    if (GLFWwindow *win = glfwCreateWindow(w, h, "h3dcheck", nullptr, nullptr)) {
        dev = H3DRenderDevice::OpenGL2;
        name = "OpenGL2";
        return win;
    }
    return nullptr;
}

}  // namespace

int main(int argc, char **argv) {
    std::string content, scene, out;
    int w = 640, h = 360;
    for (int i = 1; i + 1 < argc; i += 2) {
        std::string a = argv[i];
        if (a == "--content") content = argv[i + 1];
        else if (a == "--scene") scene = argv[i + 1];
        else if (a == "--out") out = argv[i + 1];
        else if (a == "--width") w = std::max(64, std::min(4096, std::atoi(argv[i + 1])));
        else if (a == "--height") h = std::max(64, std::min(4096, std::atoi(argv[i + 1])));
    }
    Report r;
    if (content.empty() || scene.empty() || out.empty()) {
        std::fprintf(stderr, "usage: h3dcheck --content <dir|dir> --scene <scene.xml> --out <shot.tga>\n");
        return finish(r, false, 2, "missing --content, --scene or --out");
    }
    if (!glfwInit()) return finish(r, false, 2, "no window system for OpenGL");
    H3DRenderDevice::List dev = H3DRenderDevice::OpenGL2;
    GLFWwindow *win = open_window(w, h, true, dev, r.device);
    bool up = false;
    if (win) {
        glfwMakeContextCurrent(win);
        up = h3dInit(dev);
    }
    if (win && !up && dev == H3DRenderDevice::OpenGL4) {
        // h3dInit stays marked as started after a failure, so it must be released before trying OpenGL 2,
        // and the OpenGL 2 device needs a compatibility context, not the 4.3 core one. OpenGL 4's start-up errors
        // are kept as warnings: they say why it fell back, not that the model is broken.
        drain(r);
        for (const std::string &e : r.errors) r.warnings.push_back("OpenGL 4 didn't start: " + e);
        r.errors.clear();
        h3dRelease();
        glfwDestroyWindow(win);
        win = open_window(w, h, false, dev, r.device);
        if (win) {
            glfwMakeContextCurrent(win);
            up = h3dInit(dev);
        }
    }
    if (!win) {
        glfwTerminate();
        return finish(r, false, 2, "couldn't open an OpenGL 2 or 4 window");
    }
    if (!up) {
        drain(r);
        h3dRelease();
        glfwDestroyWindow(win);
        glfwTerminate();
        return finish(r, false, 2, "Horde3D couldn't start on this graphics driver");
    }
    h3dSetOption(H3DOptions::LoadTextures, 1);
    h3dSetOption(H3DOptions::TexCompression, 0);
    h3dSetOption(H3DOptions::ShadowMapSize, 1024);

    H3DRes pipe = h3dAddResource(H3DResTypes::Pipeline, "pipelines/forward.pipeline.xml", 0);
    H3DRes lightMat = h3dAddResource(H3DResTypes::Material, "materials/light.material.xml", 0);
    H3DRes model = h3dAddResource(H3DResTypes::SceneGraph, scene.c_str(), 0);
    h3dutLoadResourcesFromDisk(content.c_str());
    drain(r);
    std::set<std::string> missing;
    for (int i = 0;; ++i) {
        H3DRes u = h3dQueryUnloadedResource(i);
        if (!u) break;
        missing.insert(h3dGetResName(u));
    }
    for (const auto &m : missing) r.errors.push_back("not loaded: " + m);
    r.loaded = h3dIsResLoaded(pipe) && h3dIsResLoaded(lightMat) && h3dIsResLoaded(model) && missing.empty();
    if (!h3dIsResLoaded(pipe) || !h3dIsResLoaded(model)) {
        h3dRelease();
        glfwDestroyWindow(win);
        glfwTerminate();
        return finish(r, false, 1, "the scene or Horde3D's pipeline didn't load");
    }

    H3DNode node = h3dAddNodes(H3DRootNode, model);
    h3dCheckNodeTransFlag(node, true);
    h3dGetNodeAABB(node, &r.mn[0], &r.mn[1], &r.mn[2], &r.mx[0], &r.mx[1], &r.mx[2]);
    float c[3], diag = 0;
    for (int k = 0; k < 3; ++k) {
        c[k] = (r.mn[k] + r.mx[k]) / 2;
        diag += (r.mx[k] - r.mn[k]) * (r.mx[k] - r.mn[k]);
    }
    float radius = std::sqrt(diag) / 2;
    if (!(radius > 0) || !std::isfinite(radius)) radius = 1;
    // Far enough that the bounding sphere fits the 45-degree view with a margin (the width is always wider).
    float dist = radius / std::sin(22.5f / 57.29578f) * 1.1f;
    H3DNode cam = h3dAddCameraNode(H3DRootNode, "Camera", pipe);
    // From the front, a little to the right and above, looking at the centre (Y up); the direction has length 1.
    const float dir[3] = {0.5f, 0.45f, 0.74f};
    const float len = std::sqrt(dir[0] * dir[0] + dir[1] * dir[1] + dir[2] * dir[2]);
    float ex = c[0] + dist * dir[0] / len, ey = c[1] + dist * dir[1] / len, ez = c[2] + dist * dir[2] / len;
    float dx = c[0] - ex, dy = c[1] - ey, dz = c[2] - ez;
    float yaw = std::atan2(-dx, -dz) * 57.29578f;
    float pitch = std::atan2(dy, std::sqrt(dx * dx + dz * dz)) * 57.29578f;
    h3dSetNodeTransform(cam, ex, ey, ez, pitch, yaw, 0, 1, 1, 1);
    h3dSetNodeParamI(cam, H3DCamera::ViewportXI, 0);
    h3dSetNodeParamI(cam, H3DCamera::ViewportYI, 0);
    h3dSetNodeParamI(cam, H3DCamera::ViewportWidthI, w);
    h3dSetNodeParamI(cam, H3DCamera::ViewportHeightI, h);
    h3dSetupCameraView(cam, 45.0f, static_cast<float>(w) / h, std::max(0.01f, dist / 100), dist * 10);
    h3dResizePipelineBuffers(pipe, w, h);
    H3DNode light = h3dAddLightNode(H3DRootNode, "Key", lightMat, "LIGHTING", "SHADOWMAP");
    h3dSetNodeTransform(light, ex, ey + dist * 0.5f, ez, pitch - 20, yaw, 0, 1, 1, 1);
    h3dSetNodeParamF(light, H3DLight::RadiusF, 0, dist * 6);
    h3dSetNodeParamF(light, H3DLight::FovF, 0, 120);
    h3dSetNodeParamI(light, H3DLight::ShadowMapCountI, 0);
    h3dSetNodeParamF(light, H3DLight::ColorF3, 0, 1.0f);
    h3dSetNodeParamF(light, H3DLight::ColorF3, 1, 1.0f);
    h3dSetNodeParamF(light, H3DLight::ColorF3, 2, 1.0f);
    h3dSetNodeParamF(light, H3DLight::ColorMultiplierF, 0, 1.2f);

    for (int f = 0; f < 3; ++f) {
        h3dRender(cam);
        h3dFinalizeFrame();
    }
    drain(r);
    int bw = 0, bh = 0;
    h3dGetRenderTargetData(0, "", 0, &bw, &bh, nullptr, nullptr, 0);
    std::vector<float> px(static_cast<size_t>(std::max(bw, 0)) * std::max(bh, 0) * 4);
    if (bw > 0 && bh > 0 &&
        h3dGetRenderTargetData(0, "", 0, nullptr, nullptr, nullptr, px.data(), static_cast<int>(px.size() * 4))) {
        r.width = bw;
        r.height = bh;
        const float *bg = &px[0];  // a corner shows the cleared background
        size_t n = static_cast<size_t>(bw) * bh, hit = 0;
        double sum = 0;
        std::set<int> seen;
        std::vector<unsigned char> rgb(n * 3);
        for (size_t i = 0; i < n; ++i) {
            const float *p = &px[i * 4];
            float d = std::fabs(p[0] - bg[0]) + std::fabs(p[1] - bg[1]) + std::fabs(p[2] - bg[2]);
            if (d > 0.03f) {
                ++hit;
                sum += (p[0] + p[1] + p[2]) / 3;
            }
            int q = 0;
            for (int k = 0; k < 3; ++k) {
                int v = static_cast<int>(std::max(0.f, std::min(1.f, p[k])) * 255 + 0.5f);
                rgb[i * 3 + k] = static_cast<unsigned char>(v);
                q = q * 16 + v / 16;
            }
            if (seen.size() < 5000) seen.insert(q);
        }
        r.coverage = static_cast<double>(hit) / n;
        r.brightness = hit ? sum / hit : 0;  // of the model's own pixels, not the background
        r.colors = static_cast<int>(seen.size());
        // TGA, 24-bit, bottom-up rows, as OpenGL reads them.
        if (std::FILE *f = std::fopen(out.c_str(), "wb")) {
            unsigned char hd[18] = {0};
            hd[2] = 2;
            hd[12] = bw & 255; hd[13] = bw >> 8; hd[14] = bh & 255; hd[15] = bh >> 8; hd[16] = 24;
            std::fwrite(hd, 1, 18, f);
            for (size_t i = 0; i < n; ++i) {
                unsigned char bgr[3] = {rgb[i * 3 + 2], rgb[i * 3 + 1], rgb[i * 3]};
                std::fwrite(bgr, 1, 3, f);
            }
            std::fclose(f);
            r.shot = out;
        }
    }
    h3dRelease();
    glfwDestroyWindow(win);
    glfwTerminate();
    if (!r.loaded) return finish(r, false, 1, "some of the scene's files didn't load");
    if (!r.errors.empty()) return finish(r, false, 1, "Horde3D reported errors");
    if (r.coverage < 0.002) return finish(r, false, 1, "nothing was drawn: the model is missing or invisible");
    if (r.brightness < 0.02) return finish(r, false, 1, "the picture is black: lighting or materials are broken");
    return finish(r, true, 0, "loaded and drew");
}
