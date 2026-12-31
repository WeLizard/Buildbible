// Локальный unwrapper на xatlas (MIT). Читает бинарный меш(и), пакует все меши в ОДИН атлас,
// отдаёт новую UV + xref (индекс исходной вершины) + индексы + чарты. Режимы: unwrap / repack.
// Сборка: g++ -std=c++17 -O2 -DXA_MULTITHREADED=0 xatlas_cli.cpp xatlas.o -o xatlas_cli.exe
#include "xatlas.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <vector>
#include <string>

namespace {

struct InMesh {
  uint32_t vc = 0, ic = 0, hasN = 0, hasUV = 0;
  std::vector<float> pos, nor, uv;
  std::vector<uint32_t> idx;
};

bool rd(FILE* f, void* p, size_t n) { return fread(p, 1, n, f) == n; }
uint32_t ru32(FILE* f) { uint32_t v = 0; rd(f, &v, 4); return v; }
float rf32(FILE* f) { float v = 0; rd(f, &v, 4); return v; }
void wu32(FILE* f, uint32_t v) { fwrite(&v, 4, 1, f); }
void wf32(FILE* f, float v) { fwrite(&v, 4, 1, f); }

bool readInput(const char* path, uint32_t& mode, uint32_t& resolution, uint32_t& padding,
               float& tpu, uint32_t& flags, uint32_t& maxIter, std::vector<InMesh>& meshes) {
  FILE* f = fopen(path, "rb");
  if (!f) { fprintf(stderr, "cannot open input %s\n", path); return false; }
  char magic[4]; rd(f, magic, 4);
  if (memcmp(magic, "XCL1", 4) != 0) { fprintf(stderr, "bad input magic\n"); fclose(f); return false; }
  mode = ru32(f);
  uint32_t meshCount = ru32(f);
  resolution = ru32(f); padding = ru32(f); tpu = rf32(f); flags = ru32(f); maxIter = ru32(f);
  meshes.resize(meshCount);
  for (uint32_t m = 0; m < meshCount; m++) {
    InMesh& M = meshes[m];
    M.vc = ru32(f); M.ic = ru32(f); M.hasN = ru32(f); M.hasUV = ru32(f);
    M.pos.resize((size_t)M.vc * 3); rd(f, M.pos.data(), (size_t)M.vc * 3 * 4);
    if (M.hasN) { M.nor.resize((size_t)M.vc * 3); rd(f, M.nor.data(), (size_t)M.vc * 3 * 4); }
    if (M.hasUV) { M.uv.resize((size_t)M.vc * 2); rd(f, M.uv.data(), (size_t)M.vc * 2 * 4); }
    M.idx.resize(M.ic); rd(f, M.idx.data(), (size_t)M.ic * 4);
  }
  fclose(f);
  return true;
}

} // namespace

int main(int argc, char** argv) {
  if (argc < 3) { fprintf(stderr, "usage: xatlas_cli <input.bin> <output.bin>\n"); return 2; }
  uint32_t mode = 0, resolution = 0, padding = 8, flags = 0, maxIter = 1;
  float tpu = 0;
  std::vector<InMesh> meshes;
  if (!readInput(argv[1], mode, resolution, padding, tpu, flags, maxIter, meshes)) return 3;
  if (meshes.empty()) { fprintf(stderr, "no meshes\n"); return 3; }

  xatlas::Atlas* atlas = xatlas::Create();

  for (const InMesh& M : meshes) {
    if (mode == 1) {
      // repack: острова из существующих UV через AddMesh + useInputMeshUvs (OriginalUvCharts,
      // согласованная намотка + точное совпадение UV-рёбер). UvMesh-путь схлопывает треугольники
      // на плотных мешах (колокализованные UV-вершины сливают острова) — проверено экспериментом.
      if (!M.hasUV) { fprintf(stderr, "repack requires input UV\n"); xatlas::Destroy(atlas); return 4; }
      xatlas::MeshDecl d;
      d.vertexPositionData = M.pos.data(); d.vertexPositionStride = 12; d.vertexCount = M.vc;
      if (M.hasN) { d.vertexNormalData = M.nor.data(); d.vertexNormalStride = 12; }
      d.vertexUvData = M.uv.data(); d.vertexUvStride = 8;
      d.indexData = M.idx.data(); d.indexCount = M.ic; d.indexFormat = xatlas::IndexFormat::UInt32;
      auto e = xatlas::AddMesh(atlas, d);
      if (e != xatlas::AddMeshError::Success) { fprintf(stderr, "AddMesh: %s\n", xatlas::StringForEnum(e)); xatlas::Destroy(atlas); return 4; }
    } else {
      xatlas::MeshDecl d;
      d.vertexPositionData = M.pos.data(); d.vertexPositionStride = 12; d.vertexCount = M.vc;
      if (M.hasN) { d.vertexNormalData = M.nor.data(); d.vertexNormalStride = 12; }
      if (M.hasUV) { d.vertexUvData = M.uv.data(); d.vertexUvStride = 8; }
      d.indexData = M.idx.data(); d.indexCount = M.ic; d.indexFormat = xatlas::IndexFormat::UInt32;
      auto e = xatlas::AddMesh(atlas, d);
      if (e != xatlas::AddMeshError::Success) { fprintf(stderr, "AddMesh: %s\n", xatlas::StringForEnum(e)); xatlas::Destroy(atlas); return 4; }
    }
  }
  xatlas::AddMeshJoin(atlas);

  xatlas::PackOptions po;
  po.resolution = resolution; po.padding = padding; po.texelsPerUnit = tpu;
  po.bilinear = true; po.blockAlign = (flags & 4) != 0; po.bruteForce = (flags & 2) != 0;
  po.rotateCharts = true; po.rotateChartsToAxis = true; po.createImage = false;

  xatlas::ChartOptions co;
  co.maxIterations = maxIter ? maxIter : 1;
  if (mode == 1) {
    // repack: острова из существующих UV (useInputMeshUvs), затем только перепаковка
    co.useInputMeshUvs = true; co.fixWinding = (flags & 1) != 0;
    xatlas::ComputeCharts(atlas, co);
    xatlas::PackCharts(atlas, po);
  } else {
    co.fixWinding = (flags & 1) != 0; co.useInputMeshUvs = (flags & 8) != 0;
    xatlas::ComputeCharts(atlas, co);
    xatlas::PackCharts(atlas, po);
  }

  FILE* f = fopen(argv[2], "wb");
  if (!f) { fprintf(stderr, "cannot open output %s\n", argv[2]); xatlas::Destroy(atlas); return 5; }
  fwrite("XOU1", 1, 4, f);
  wu32(f, atlas->width); wu32(f, atlas->height); wf32(f, atlas->texelsPerUnit);
  wf32(f, atlas->utilization && atlas->atlasCount ? atlas->utilization[0] : 0.0f);
  wu32(f, atlas->chartCount); wu32(f, atlas->meshCount);
  for (uint32_t mi = 0; mi < atlas->meshCount; mi++) {
    const xatlas::Mesh& M = atlas->meshes[mi];
    wu32(f, M.vertexCount); wu32(f, M.indexCount); wu32(f, M.chartCount);
    for (uint32_t v = 0; v < M.vertexCount; v++) {
      const xatlas::Vertex& V = M.vertexArray[v];
      wf32(f, V.uv[0]); wf32(f, V.uv[1]); wu32(f, V.xref);
      int32_t ci = V.chartIndex, ai = V.atlasIndex;
      fwrite(&ci, 4, 1, f); fwrite(&ai, 4, 1, f);
    }
    fwrite(M.indexArray, 4, M.indexCount, f);
    for (uint32_t c = 0; c < M.chartCount; c++) {
      const xatlas::Chart& C = M.chartArray[c];
      wu32(f, C.faceCount); wu32(f, C.atlasIndex); wu32(f, (uint32_t)C.type); wu32(f, C.material);
      fwrite(C.faceArray, 4, C.faceCount, f);
    }
  }
  fclose(f);
  fprintf(stderr, "ok: atlas %ux%u charts=%u meshes=%u tpu=%.3f\n", atlas->width, atlas->height, atlas->chartCount, atlas->meshCount, atlas->texelsPerUnit);
  xatlas::Destroy(atlas);
  return 0;
}
