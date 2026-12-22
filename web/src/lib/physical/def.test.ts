import { describe, expect, it } from "vitest";
import { isKnownOrientation, orientationTransform, parseDef, tokenizeDef } from "./def";

/**
 * 这些用例的语法形状全部取自本仓库真实产物 `design.def`（OpenROAD 生成）的实测写法，
 * 数字断言与 `scratch/verify_def_parse.mjs` 对真实文件的取证一致：
 * bus 位方括号、`*` 续值、不带宽度的 ROUTED/NEW、裸 `RECT` 相对坐标、单行 TRACKS/GCELLGRID、
 * DIEAREA 对角两点、过孔名成焊盘。
 */
const HEAD = [
  "DEF 5.8 ;",
  "VERSION 5.8 ;",
  "DIVIDERCHAR \"/\" ;",
  "BUSBITCHARS \"[]\" ;",
  "DESIGN fifo ;",
  "UNITS DISTANCE MICRONS 1000 ;",
].join("\n");

function def(body: string): string {
  return `${HEAD}\n${body}\nEND DESIGN\n`;
}

const FULL = def(`
DIEAREA ( 0 0 ) ( 20000 20000 ) ;

NONDEFAULTRULES 1 ;
  + NDR_2W2S
  + PRIORITY 1 ;
  + SPACING RANGE 140 400 ;
  + LAYER Metal2 WIDTH 200 ;
END NONDEFAULTRULES

ROW ROW_0 CoreSite 0 7560 N DO 416 BY 1 STEP 480 0 ;
TRACKS X 480 DO 437 STEP 480 LAYER Metal1 ;
GCELLGRID X 0 DO 40 STEP 1600 ;

COMPONENTS 3 :
  - u0 INV_X1 PLACED ( 0 7560 ) FS ;
  - u1 DFF_X1 FIXED ( 480 7560 ) N ;
  - u2 ECC_X1 PLACED ( 960 7560 ) XX ;
END COMPONENTS

PINS 2 :
  - clk + NET clk + DIRECTION INPUT + USE SIGNAL
    + LAYER Metal2 ( -100 -100 ) ( 100 100 )
    + PLACED ( 1000 10000 ) N ;
  - din[0] + NET din[0] + DIRECTION INPUT
    + LAYER Metal1 ( 0 0 ) ( 200 400 )
    + PLACED ( 500 500 ) N ;
END PINS

SPECIALNETS 2 :
  - VDD ( u0 VDD ) ( u1 VDD ) + USE POWER ;
  - VSS ( u0 VSS ) + SPECIAL Metal1 ( 100 100 ) ( * 19900 ) ;
END SPECIALNETS

NETS 3 :
  - clk ( u0 A ) ( u1 CK )
    + ROUTED Metal2 ( 1000 1000 ) ( 2000 1000 )
    + NEW Metal2 ( 3000 1000 ) RECT ( -100 -570 100 0 )
    + NEW Metal2 TAPER ( 4000 1000 ) ( * 2000 ) Via2_YX ;
  - din[0] ( u0 D )
    + ROUTED Metal2 ( 94560 420 0 ) ( * 840 ) ;
  - n2 ( u0 Q )
    + ROUTED Metal1 ( 100 100 ) ( 200 100 ) Via1_XY ;
END NETS
`);

describe("tokenizeDef", () => {
  it("bus 位方括号属于标识符，不是分隔符", () => {
    // `BUSBITCHARS "[]"`：把方括号当标点会把 din[0] 截成 din，22 个端口塌成 8 个。
    const texts = tokenizeDef("din[0] ; rd_ptr[3]").map((token) => token.text);
    expect(texts).toEqual(["din[0]", ";", "rd_ptr[3]"]);
  });

  it("`#` 注释到行尾，圆括号/花括号/分号成独立标点", () => {
    const tokens = tokenizeDef("DESIGN t ; # trailing comment\n{ a } ( 1 2 )");
    expect(tokens.map((token) => token.kind)).toEqual([
      "word",
      "word",
      "punct",
      "punct",
      "word",
      "punct",
      "punct",
      "word",
      "word",
      "punct",
    ]);
  });

  it("引号串保留原文，负数是一个完整数字 token", () => {
    const tokens = tokenizeDef('BUSBITCHARS "[]" ; ROUTED Metal2 ( -100 -570 ) ;');
    expect(tokens[1]).toEqual({ text: "[]", upper: "[]", kind: "string" });
    expect(tokens.map((token) => token.text)).toContain("-570");
  });

  it("引号没闭合时收掉剩余内容，不再往后扫", () => {
    const tokens = tokenizeDef('VERSION 5.8 "oops');
    expect(tokens[tokens.length - 1]).toMatchObject({ kind: "string", text: "oops" });
  });
});

describe("朝向表", () => {
  it("只认 DEF 的 8 个标准朝向，表外值不当成已知", () => {
    expect(isKnownOrientation("N")).toBe(true);
    expect(isKnownOrientation("fs")).toBe(true);
    expect(isKnownOrientation("XX")).toBe(false);
    expect(isKnownOrientation("")).toBe(false);
  });

  it("orientationTransform 给出旋转角与镜像位，未知值按恒等", () => {
    expect(orientationTransform("N")).toEqual({ rotation: 0, mirror: false });
    expect(orientationTransform("FS")).toEqual({ rotation: 180, mirror: true });
    expect(orientationTransform("E")).toEqual({ rotation: 90, mirror: false });
    expect(orientationTransform("FW")).toEqual({ rotation: 270, mirror: true });
    expect(orientationTransform("XX")).toEqual({ rotation: 0, mirror: false });
  });
});

describe("parseDef 文件头与几何骨架", () => {
  const design = parseDef(FULL);

  it("DESIGN 名不被 END DESIGN 改写，单位按 MICRONS 反算", () => {
    expect(design.designName).toBe("fifo");
    expect(design.source).toBe("def");
    expect(design.units.dbuInMicrons).toBeCloseTo(0.001);
    expect(design.units.plausible).toBe(true);
    expect(design.units.note).toBeNull();
  });

  it("DIEAREA 的两个对角点展开成四角闭合并给出 die 盒", () => {
    expect(design.die).toEqual({ minX: 0, minY: 0, maxX: 20000, maxY: 20000 });
    const die = design.shapes.find((entry) => entry.layer === "DIEAREA");
    expect(die?.role).toBe("die-area");
    expect(die?.points).toHaveLength(4);
    expect(die?.widthSource).toBe("explicit");
  });

  it("TRACKS / GCELLGRID / DEF 头按结构跳过并计数，不当成空文件", () => {
    expect(design.limits.skippedSections).toBe(3);
    // 跳过的段不能污染层清单：TRACKS 里的 Metal1 是参数，不是新层。
    expect(design.layers.map((entry) => entry.name)).toEqual(["DIEAREA", "Metal2", "Metal1", "Via2", "Via1"]);
  });

  it("ROW 记录站点、重复数与步距（行高需 LEF，本产物没有）", () => {
    expect(design.rows).toHaveLength(1);
    expect(design.rows[0]).toEqual({
      name: "ROW_0",
      site: "CoreSite",
      x: 0,
      y: 7560,
      orientation: "N",
      countX: 416,
      countY: 1,
      stepX: 480,
      stepY: 0,
    });
  });
});

describe("parseDef COMPONENTS", () => {
  const design = parseDef(FULL);

  it("PLACED/FIXED 都算已放置，原点和朝向按原文记录", () => {
    expect(design.components).toHaveLength(3);
    expect(design.components[0]).toEqual({
      name: "u0",
      cell: "INV_X1",
      x: 0,
      y: 7560,
      orientation: "FS",
      placed: true,
    });
    expect(design.components[1]).toMatchObject({ name: "u1", x: 480, placed: true });
    expect(design.stats.components).toBe(3);
  });

  it("未知朝向保留原文并告警，不悄悄当成 N", () => {
    expect(design.components[2]?.orientation).toBe("XX");
    expect(design.warnings.some((text) => text.includes('unknown orientation "XX"'))).toBe(true);
  });
});

describe("parseDef PINS", () => {
  const design = parseDef(FULL);

  it("端口名带 bus 位仍然完整", () => {
    expect(design.ports.map((port) => port.name)).toEqual(["clk", "din[0]"]);
    expect(design.ports[1]).toMatchObject({ net: "din[0]", direction: "INPUT", layer: "Metal1" });
    expect(design.ports[0]).toMatchObject({ direction: "INPUT", use: "SIGNAL" });
  });

  it("引脚矩形相对 PLACED 原点展开成绝对坐标", () => {
    const clk = design.ports[0];
    expect(clk?.shapes).toHaveLength(1);
    expect(clk?.shapes[0]?.bbox).toEqual({ minX: 900, minY: 9900, maxX: 1100, maxY: 10100 });
    expect(clk?.shapes[0]?.role).toBe("pin");
    expect(clk?.shapes[0]?.label).toBe("clk");
    expect(design.ports[1]?.shapes[0]?.bbox).toEqual({ minX: 500, minY: 500, maxX: 700, maxY: 900 });
  });
});

describe("parseDef 网络与路由", () => {
  const design = parseDef(FULL);

  it("端子配对与路由条数分别计数，SPECIALNETS 也在清单里", () => {
    expect(design.nets).toHaveLength(5);
    expect(design.nets.find((net) => net.name === "clk")).toEqual({ name: "clk", terms: 2, routes: 3 });
    expect(design.nets.find((net) => net.name === "VDD")).toEqual({ name: "VDD", terms: 2, routes: 0 });
  });

  it("NONDEFAULTRULES 的宽度用于不带宽度的走线，来源标 rule", () => {
    const paths = design.shapes.filter((entry) => entry.kind === "path" && entry.net === "clk");
    expect(paths).toHaveLength(2);
    expect(paths[0]).toMatchObject({ layer: "Metal2", width: 200, widthSource: "rule" });
    // 段与段的相邻端点各成一条路径，不串成一条长链。
    expect(paths[0]?.points).toEqual([
      { x: 1000, y: 1000 },
      { x: 2000, y: 1000 },
    ]);
  });

  it("既无规则又无实测时退回示意宽度并标 fallback", () => {
    const path = design.shapes.find((entry) => entry.kind === "path" && entry.net === "n2");
    expect(path).toMatchObject({ layer: "Metal1", widthSource: "fallback" });
  });

  it("`*` 沿用同一语句的上一个点", () => {
    const path = design.shapes.find((entry) => entry.kind === "path" && entry.net === "din[0]");
    expect(path?.points).toEqual([
      { x: 94560, y: 420 },
      { x: 94560, y: 840 },
    ]);
  });

  it("裸 RECT 的坐标相对段尾点展开，并取代宽度推定的存根", () => {
    const clkShapes = design.shapes.filter((entry) => entry.net === "clk" && entry.layer === "Metal2");
    // 引脚先于网络录入；随后 ROUTED 折线 → RECT 精确形状 → TAPER 折线。
    expect(clkShapes.map((entry) => `${entry.kind}:${entry.role}`)).toEqual([
      "polygon:pin",
      "path:wire",
      "polygon:wire",
      "path:wire",
    ]);
    const rect = clkShapes.find((entry) => entry.role === "wire" && entry.kind === "polygon");
    expect(rect?.bbox).toEqual({ minX: 2900, minY: 430, maxX: 3100, maxY: 1000 });
    expect(rect?.widthSource).toBe("explicit");
    // 同一段只有一个点：RECT 已给出精确几何，不应再叠一个方形存根。
    expect(clkShapes.filter((entry) => entry.role === "wire" && entry.kind === "polygon")).toHaveLength(1);
  });

  it("过孔名生成方形焊盘，尺寸来源如实标注", () => {
    expect(design.stats.vias).toBe(2);
    const via = design.shapes.find((entry) => entry.layer === "Via2");
    expect(via).toMatchObject({ role: "via", label: "Via2_YX", widthSource: "fallback" });
    expect(via?.bbox).toEqual({ minX: 3910, minY: 1910, maxX: 4090, maxY: 2090 });
    expect(design.shapes.find((entry) => entry.layer === "Via1")?.bbox).toEqual({
      minX: 110,
      minY: 10,
      maxX: 290,
      maxY: 190,
    });
  });

  it("层角色取层的规范角色，同时保留各形状角色计数", () => {
    const metal2 = design.layers.find((entry) => entry.name === "Metal2");
    expect(metal2?.role).toBe("wire");
    expect(metal2?.roles).toEqual({ pin: 1, wire: 4 });
    expect(design.layers.find((entry) => entry.name === "Metal1")?.roles).toEqual({ pin: 1, wire: 2 });
  });

  it("只留下两条与实测对应的诚实告警", () => {
    expect(design.warnings.filter((text) => text.includes("Taper"))).toHaveLength(1);
    expect(design.warnings.some((text) => text.includes("1 coordinate group(s)"))).toBe(true);
    expect(design.warnings).toHaveLength(3);
  });
});

describe("parseDef 降级路径", () => {
  it("SPECIALNETS 的 + SPECIAL 走线按路由解析，不被当成端子吞掉", () => {
    const design = parseDef(def(`
SPECIALNETS 1 :
  - VDD ( u0 VDD ) + SPECIAL Metal1 ( 100 100 ) ( * 19900 ) ;
END SPECIALNETS
`));
    const path = design.shapes.find((entry) => entry.kind === "path");
    expect(path).toMatchObject({ layer: "Metal1", net: "VDD" });
    expect(path?.points).toEqual([
      { x: 100, y: 100 },
      { x: 100, y: 19900 },
    ]);
    expect(design.nets[0]).toMatchObject({ name: "VDD", terms: 1, routes: 1 });
  });

  it("`*` 写在语句开头时接上上一段尾点", () => {
    const design = parseDef(def(`
NETS 1 :
  - n ( u A )
    + ROUTED Metal2 ( 1000 1000 ) ( 2000 1000 )
    + NEW Metal2 ( * 3000 ) ;
END NETS
`));
    // 规范允许跨 NEW 续写：这里必须落在 (2000,3000)，而不是凭空丢点或补 0。
    const stub = design.shapes.find((entry) => entry.kind === "polygon" && entry.layer === "Metal2");
    expect(stub?.bbox).toEqual({ minX: 1910, minY: 2910, maxX: 2090, maxY: 3090 });
  });

  it("开头就写 `*` 且无参照点时丢点，绝不编一个 0 坐标", () => {
    const design = parseDef(def(`
NETS 1 :
  - n ( u A ) + ROUTED Metal2 ( * 500 ) ;
END NETS
`));
    expect(design.shapes).toHaveLength(0);
    expect(design.nets[0]).toMatchObject({ routes: 0 });
  });

  it("数字 token 不会被当成过孔名凭空造层，只告警一次", () => {
    const design = parseDef(def(`
NETS 1 :
  - n ( u A ) + NEW Metal1 ( 100 100 ) ( 200 100 ) 570 ;
END NETS
`));
    expect(design.layers.map((entry) => entry.name)).not.toContain("570");
    expect(design.stats.vias).toBe(0);
    const noisy = design.warnings.filter((text) => text.includes('Unexpected numeric token "570"'));
    expect(noisy).toHaveLength(1);
    expect(noisy[0]).toContain('net "n" on layer Metal1');
  });

  it("STRIPE 参数整段吞掉：不编几何，也不把参数读成走线点", () => {
    const design = parseDef(def(`
NETS 1 :
  - n ( u A ) + ROUTED Metal2 ( 100 100 ) STRIPE Metal2 ( 0 0 ) ( 10 10 ) VERTICAL ;
END NETS
`));
    expect(design.stats.vias).toBe(0);
    expect(design.layers.map((entry) => entry.name)).not.toContain("VERTICAL");
    expect(design.warnings.some((text) => text.includes('Route shape "STRIPE"'))).toBe(true);
    // 只有 (100,100) 这一个真点：按段宽画一个方形存根。
    expect(design.shapes).toHaveLength(1);
    expect(design.shapes[0]?.kind).toBe("polygon");
  });

  it("widthHints 让无宽度的走线用同批实测值，来源标 measured", () => {
    const design = parseDef(
      def(`
NETS 1 :
  - n ( u A ) + ROUTED Metal3 ( 100 100 ) ( 900 100 ) ;
END NETS
`),
      { widthHints: new Map([["Metal3", 160]]) },
    );
    expect(design.shapes[0]).toMatchObject({ width: 160, widthSource: "measured" });
  });

  it("缺少 UNITS 时按 1 dbu = 1nm 兜底并说明", () => {
    const design = parseDef('DESIGN t ;\nDIEAREA ( 0 0 ) ( 10 10 ) ;\nEND DESIGN\n');
    expect(design.units.dbuInMicrons).toBe(0.001);
    expect(design.warnings.some((text) => text.includes("no UNITS DISTANCE MICRONS statement"))).toBe(true);
  });

  it("有 UNITS 但读不出数值时也告警，两处不重复报", () => {
    const broken = parseDef('DESIGN t ;\nUNITS DISTANCE MICRONS ;\nEND DESIGN\n');
    expect(broken.warnings.filter((text) => text.includes("UNITS"))).toHaveLength(1);
    expect(broken.warnings[0]).toContain("has no DISTANCE MICRONS value");
    expect(broken.units.dbuInMicrons).toBe(0.001);
  });

  it("DIEAREA 点太少时不编边界，只告警", () => {
    const design = parseDef('DESIGN t ;\nDIEAREA ( 0 0 ) ;\nEND DESIGN\n');
    expect(design.die).toBeNull();
    expect(design.warnings.some((text) => text.includes("DIEAREA has fewer than 2 readable points"))).toBe(true);
  });

  it("带 END 的未知整段只计一次，段体不被逐条重复计数", () => {
    const design = parseDef(def(`
BLOCKAGES 2 :
  - u0 + PLACED ( 0 0 ) N LAYER Metal1 RECT ( 0 0 ) ( 1 1 ) ;
  - u1 + COVERED ( 0 0 ) N LAYER Metal2 RECT ( 0 0 ) ( 1 1 ) ;
END BLOCKAGES
NETS 1 :
  - n ( u A ) + ROUTED Metal2 ( 10 10 ) ( 20 10 ) ;
END NETS
`));
    expect(design.limits.skippedSections).toBe(2); // DEF 头 + BLOCKAGES 整段
    expect(design.layers.map((entry) => entry.name)).toEqual(["Metal2"]);
    expect(design.nets).toHaveLength(1);
  });

  it("空文本与只有文件头的内容得到空设计而不是报错", () => {
    expect(parseDef("").shapes).toEqual([]);
    const onlyHead = parseDef(HEAD);
    expect(onlyHead.die).toBeNull();
    expect(onlyHead.nets).toEqual([]);
    expect(onlyHead.warnings).toEqual([]);
  });
});
