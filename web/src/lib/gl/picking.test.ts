import { describe, expect, it } from "vitest";
import {
  inflateBox,
  pickNearest,
  pointOnRay,
  rayBoxEntry,
  raySegmentHit,
  sortPickHits,
} from "./picking";
import { boxFromRect, emptyBox3, flipBoxY, type Pickable3D } from "./scene";
import type { Ray } from "./camera";

/** 俯视射线：与 camera.screenRay 在顶视下的输出同型（方向 -Z）。 */
function downward(x: number, y: number, z = 500): Ray {
  return { origin: [x, y, z], direction: [0, 0, -1] };
}

const BOX = flipBoxY(boxFromRect(0, 0, 100, 100, 0, 20)); // 世界 y∈[-100,0]，z∈[0,20]

describe("rayBoxEntry", () => {
  it("从上方穿过盒体返回入射距离", () => {
    expect(rayBoxEntry(downward(50, -50), BOX)).toBeCloseTo(480, 6);
  });

  it("落在盒外返回 null", () => {
    expect(rayBoxEntry(downward(150, -50), BOX)).toBeNull();
    expect(rayBoxEntry(downward(50, 150), BOX)).toBeNull();
  });

  it("射线起点在盒内时距离取 0（不返回负值）", () => {
    expect(rayBoxEntry(downward(50, -50, 10), BOX)).toBe(0);
  });

  it("盒体在射线后方返回 null", () => {
    expect(rayBoxEntry({ origin: [50, -50, -10], direction: [0, 0, -1] }, BOX)).toBeNull();
  });

  it("与某个轴平行时仍做该轴的区间判定", () => {
    const sideways: Ray = { origin: [-20, -50, 10], direction: [1, 0, 0] };
    expect(rayBoxEntry(sideways, BOX)).toBeCloseTo(20, 6);
    const outsideLayer: Ray = { origin: [-20, -50, 900], direction: [1, 0, 0] };
    expect(rayBoxEntry(outsideLayer, BOX)).toBeNull();
  });

  it("空盒不参与拾取", () => {
    expect(rayBoxEntry(downward(0, 0), emptyBox3())).toBeNull();
  });
});

describe("pickNearest", () => {
  const near: Pickable3D = { id: "port", role: "port", bounds: boxFromRect(-10, -10, 20, 20, 100, 120) };
  const far: Pickable3D = { id: "body", role: "block-body", bounds: boxFromRect(-40, -40, 80, 80, 0, 20) };

  it("多个候选取沿射线最近的一个", () => {
    const hit = pickNearest(downward(0, 0, 400), [far, near]);
    expect(hit?.entry.id).toBe("port");
    expect(hit?.t).toBeCloseTo(280, 6);
    expect(hit?.point[2]).toBeCloseTo(120, 6);
  });

  it("filter 跳过候选，stopAt 限制深度", () => {
    expect(pickNearest(downward(0, 0, 400), [far, near], { filter: (e) => e.id === "body" })?.entry.id).toBe("body");
    expect(pickNearest(downward(0, 0, 400), [near], { stopAt: 10 })).toBeNull();
  });

  it("slack 让擦边与细层条带也能点中", () => {
    const entry: Pickable3D = { id: "layer", role: "layer", bounds: BOX };
    const ray = downward(110, -90, 400);
    expect(pickNearest(ray, [entry], { slack: 0 })).toBeNull();
    expect(pickNearest(ray, [entry], { slack: 20 })?.entry.id).toBe("layer");
  });

  it("空候选集合返回 null", () => {
    expect(pickNearest(downward(0, 0), [])).toBeNull();
  });
});

describe("raySegmentHit", () => {
  const segFrom: [number, number, number] = [0, 0, 40];
  const segTo: [number, number, number] = [100, 0, 40];

  it("正中对有限线段返回线段上的最近点", () => {
    const hit = raySegmentHit(downward(50, 2, 200), segFrom, segTo, 4);
    expect(hit).not.toBeNull();
    expect(hit!.t).toBeCloseTo(160, 6);
    expect(hit!.point).toEqual([50, 0, 40]);
  });

  it("超出半径返回 null", () => {
    expect(raySegmentHit(downward(50, 20, 200), segFrom, segTo, 4)).toBeNull();
  });

  it("靠近端点时 s 被夹住（不延伸到无限长直线）", () => {
    const hit = raySegmentHit(downward(-6, 0, 200), segFrom, segTo, 10);
    expect(hit).not.toBeNull();
    expect(hit!.point).toEqual([0, 0, 40]);
    expect(raySegmentHit(downward(-30, 0, 200), segFrom, segTo, 10)).toBeNull();
  });

  it("零长度线段与共线平行射线都不命中", () => {
    expect(raySegmentHit(downward(0, 0), [0, 0, 1], [0, 0, 1], 5)).toBeNull();
    const along: Ray = { origin: [-10, 0, 40], direction: [1, 0, 0] };
    expect(raySegmentHit(along, segFrom, segTo, 5)).toBeNull();
  });

  it("射线反方向的线段不命中", () => {
    const away: Ray = { origin: [50, 0, 200], direction: [0, 0, 1] };
    expect(raySegmentHit(away, segFrom, segTo, 10)).toBeNull();
  });
});

describe("辅助函数", () => {
  it("inflateBox 六面等量外扩", () => {
    expect(inflateBox(boxFromRect(0, 0, 10, 10, 0, 2), 3)).toEqual({
      minX: -3,
      maxX: 13,
      minY: -3,
      maxY: 13,
      minZ: -3,
      maxZ: 5,
    });
  });

  it("pointOnRay 按方向推进", () => {
    expect(pointOnRay({ origin: [1, 2, 3], direction: [0, 1, 0] }, 4)).toEqual([1, 6, 3]);
  });

  it("sortPickHits 按距离升序且不改动入参", () => {
    const hits = [{ t: 5 }, { t: 1 }, { t: 3 }];
    expect(sortPickHits(hits).map((h) => h.t)).toEqual([1, 3, 5]);
    expect(hits.map((h) => h.t)).toEqual([5, 1, 3]);
  });
});
