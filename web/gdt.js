// Draws GD&T symbols, feature control frames and part drawings. server/gdt.py checks what Claude wrote, and
// this only draws it. Sizes are in letter heights (h), from ASME Y14.5-2018 appendix C: a frame is 2h tall.
"use strict";

const GDT_MARK = /\[(fcf|gdt):([^\][]*)\]/g;
const GDT_FONT = "Arial, Helvetica, sans-serif";
const GDT_CHARACTERISTICS = ["straightness", "flatness", "circularity", "cylindricity", "profile of a line", "profile of a surface",
  "angularity", "perpendicularity", "parallelism", "position", "circular runout", "total runout"];
const GDT_LINE = 0.1;

const gdtEscape = (text) => String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const gdtNumber = (value) => String(Math.round(value * 1000) / 1000);

const gdtPen = document.createElement("canvas").getContext("2d");
function gdtTextWidth(text, h = 1) {
  gdtPen.font = `100px ${GDT_FONT}`;
  return (gdtPen.measureText(text).width / 100) * h * 1.397; // Arial's capitals are 0.716 of its size.
}

function gdtText(text, x, y, h = 1, anchor = "middle") {
  return `<text x="${gdtNumber(x)}" y="${gdtNumber(y + h / 2)}" font-family="${GDT_FONT}" font-size="${gdtNumber(h * 1.397)}" text-anchor="${anchor}" fill="currentColor" stroke="none">${gdtEscape(text)}</text>`;
}

const gdtPath = (d, more = "") => `<path d="${d}" ${more}/>`;
const gdtCircle = (x, y, r, more = "") => `<circle cx="${gdtNumber(x)}" cy="${gdtNumber(y)}" r="${gdtNumber(r)}" ${more}/>`;

// A filled arrowhead with its point at x, y, pointing along the angle (degrees, y down).
function gdtArrow(x, y, angle, length = 0.8, width = 0.5) {
  const a = (angle * Math.PI) / 180;
  const back = [x - length * Math.cos(a), y - length * Math.sin(a)];
  const side = [(-Math.sin(a) * width) / 2, (Math.cos(a) * width) / 2];
  const point = (px, py) => `${gdtNumber(px)},${gdtNumber(py)}`;
  return `<polygon points="${point(x, y)} ${point(back[0] + side[0], back[1] + side[1])} ${point(back[0] - side[0], back[1] - side[1])}" fill="currentColor" stroke="none"/>`;
}

const gdtCircled = (letter) => gdtCircle(0, 0, 0.78) + gdtText(letter, 0, 0, 0.85);
const gdtBoxed = (letters) => gdtPath("M-1.05,-.75 H1.05 L1.45,0 L1.05,.75 H-1.05 L-1.45,0 Z") + gdtText(letters, 0, 0, 0.9);
const gdtRunout = (x) => gdtPath(`M${x - 0.75},.75 L${x + 0.4},-.4`) + gdtArrow(x + 0.75, -0.75, -45, 0.8, 0.6);

// Each symbol is drawn around 0,0 with h = 1. The first number is half its width.
const GDT_SYMBOLS = {
  straightness: [1, () => gdtPath("M-1,0 H1")],
  flatness: [1.04, () => gdtPath("M-1.04,.5 H.46 L1.04,-.5 H-.46 Z")],
  circularity: [0.75, () => gdtCircle(0, 0, 0.75)],
  cylindricity: [0.87, () => gdtCircle(0, 0, 0.5) + gdtPath("M-.866,.5 L0,-1 M0,1 L.866,-.5")],
  "profile of a line": [1, () => gdtPath("M-1,.5 A1,1 0 0 1 1,.5")],
  "profile of a surface": [1, () => gdtPath("M-1,.5 A1,1 0 0 1 1,.5 Z")],
  angularity: [0.75, () => gdtPath("M.75,-.433 L-.75,.433 H.75")],
  perpendicularity: [1, () => gdtPath("M-1,.75 H1 M0,.75 V-.75")],
  parallelism: [0.75, () => gdtPath("M-.733,.75 L.133,-.75 M-.133,.75 L.733,-.75")],
  position: [0.75, () => gdtCircle(0, 0, 0.5) + gdtPath("M-.75,0 H.75 M0,-.75 V.75")],
  "circular runout": [0.75, () => gdtRunout(0)],
  "total runout": [1.3, () => gdtRunout(-0.55) + gdtRunout(0.55) + gdtPath("M-1.3,.75 H-.2")],
  mmc: [0.78, () => gdtCircled("M")],
  lmc: [0.78, () => gdtCircled("L")],
  projected: [0.78, () => gdtCircled("P")],
  "free state": [0.78, () => gdtCircled("F")],
  "tangent plane": [0.78, () => gdtCircled("T")],
  unequal: [0.78, () => gdtCircled("U")],
  independency: [0.78, () => gdtCircle(0, 0, 0.78) + gdtPath("M0,-.42 V.42 M-.2,-.42 H.2 M-.2,.42 H.2")],
  statistical: [1.45, () => gdtBoxed("ST")],
  "continuous feature": [1.45, () => gdtBoxed("CF")],
  translation: [0.65, () => gdtPath("M-.55,-.7 L.65,0 L-.55,.7 Z")],
  dynamic: [0.5, () => gdtPath("M0,-.7 L.5,.6 H-.5 Z")],
  diameter: [0.62, () => gdtCircle(0, 0, 0.5) + gdtPath("M-.433,.75 L.433,-.75")],
  square: [0.5, () => gdtPath("M-.5,-.5 H.5 V.5 H-.5 Z")],
  "arc length": [0.9, () => gdtPath("M-.9,.2 A1.4,1.4 0 0 1 .9,.2")],
  "dimension origin": [1.3, () => gdtCircle(-0.6, 0, 0.5) + gdtPath("M-.6,-1 V1 M-1.1,0 H.7") + gdtArrow(1.3, 0, 0)],
  between: [1.3, () => gdtPath("M-.6,0 H.6") + gdtArrow(1.3, 0, 0) + gdtArrow(-1.3, 0, 180)],
  "from-to": [1, () => gdtPath("M-1,0 H.3") + gdtArrow(1, 0, 0)],
  "all around": [1.6, () => gdtPath("M-1,.35 L0,0 H1.6") + gdtArrow(-1.6, 0.56, 160.7) + gdtCircle(0, 0, 0.5)],
  "all over": [1.6, () => gdtPath("M-1,.35 L0,0 H1.6") + gdtArrow(-1.6, 0.56, 160.7) + gdtCircle(0, 0, 0.4) + gdtCircle(0, 0, 0.7)],
  counterbore: [1, () => gdtPath("M-1,-.5 V.5 H1 V-.5")],
  spotface: [1, () => gdtPath("M-1,-.6 V.6 H1 V-.6") + gdtText("SF", 0, -0.05, 0.75)],
  countersink: [1, () => gdtPath("M-1,-.5 L0,.5 L1,-.5")],
  depth: [0.6, () => gdtPath("M-.6,-.7 H.6 M0,-.7 V.1") + gdtArrow(0, 0.75, 90)],
};
const GDT_MODIFIERS = { M: "mmc", L: "lmc", P: "projected", F: "free state", T: "tangent plane", U: "unequal", ST: "statistical", DYN: "dynamic", TR: "translation" };

// --- Laying out a line of text, symbols and frames. Each piece is { width, height, svg }, from its top left corner.

function gdtSymbolPiece(name) {
  const datum = /^datum ([A-Z]{1,2})$/.exec(name);
  if (datum) return gdtDatumPiece(datum[1]);
  const [half, draw] = GDT_SYMBOLS[name];
  return { width: 2 * half, height: 2, svg: `<g transform="translate(${gdtNumber(half)},1)">${draw()}</g>` };
}

function gdtDatumPiece(letter) {
  const width = Math.max(2, gdtTextWidth(letter) + 1);
  const middle = width / 2;
  return { width, height: 3.6, svg: `<polygon points="${middle - 0.6},0 ${middle + 0.6},0 ${middle},1" fill="currentColor" stroke="none"/>`
    + gdtPath(`M${middle},1 V1.6 M.05,1.6 H${width - 0.05} V3.55 H.05 Z`) + gdtText(letter, middle, 2.6) };
}

// A compartment's text, such as "dia 0.25 (M) 14", as text and symbols in a row.
function gdtCell(text) {
  const pieces = [];
  let x = 0.5;
  for (const token of text.replace(/\bsph dia\b/gi, "S dia").split(/(\bdia\b|\([A-Z]+\))/i).map((part) => part.trim()).filter(Boolean)) {
    const modifier = /^\(([A-Z]+)\)$/i.exec(token);
    const name = modifier ? GDT_MODIFIERS[modifier[1].toUpperCase()] : token.toLowerCase() === "dia" ? "diameter" : null;
    if (name) {
      const piece = gdtSymbolPiece(name);
      pieces.push(`<g transform="translate(${gdtNumber(x)},0)">${piece.svg}</g>`);
      x += piece.width + 0.25;
    } else {
      pieces.push(gdtText(token.toUpperCase(), x, 1, 1, "start"));
      x += gdtTextWidth(token.toUpperCase()) + 0.25;
    }
  }
  return { width: Math.max(2, x + 0.25), svg: pieces.join("") };
}

function gdtFramePiece(text) {
  const rows = text.split("//").map((row) => {
    const cells = row.split("|").map((cell) => cell.trim().replace(/\s+/g, " "));
    const symbol = GDT_CHARACTERISTICS.includes(cells[0].toLowerCase()) ? cells.shift().toLowerCase() : "";
    return { symbol, cells: cells.map(gdtCell) };
  });
  const symbolWidth = Math.max(...rows.filter((row) => row.symbol).map((row) => 2 * GDT_SYMBOLS[row.symbol][0])) + 1;
  // The tolerances line up, as they do in a composite frame.
  const first = Math.max(...rows.map((row) => row.cells[0].width));
  let svg = "";
  let width = 0;
  rows.forEach((row, index) => {
    const y = index * 2;
    if (row.symbol) {
      let span = 1;
      while (rows[index + span] && !rows[index + span].symbol) span += 1;
      svg += gdtPath(`M0,${y} H${gdtNumber(symbolWidth)} V${y + span * 2} H0 Z`)
        + `<g transform="translate(${gdtNumber(symbolWidth / 2)},${y + span})">${GDT_SYMBOLS[row.symbol][1]()}</g>`;
    }
    let x = symbolWidth;
    row.cells.forEach((cell, place) => {
      const wide = place === 0 ? first : cell.width;
      svg += gdtPath(`M${gdtNumber(x)},${y} H${gdtNumber(x + wide)} V${y + 2} H${gdtNumber(x)} Z`)
        + `<g transform="translate(${gdtNumber(x + (wide - cell.width) / 2)},${y})">${cell.svg}</g>`;
      x += wide;
    });
    width = Math.max(width, x);
  });
  return { width, height: rows.length * 2, svg, frame: true };
}

function gdtLine(text) {
  const pieces = [];
  let at = 0;
  for (const match of String(text).matchAll(GDT_MARK)) {
    pieces.push(text.slice(at, match.index));
    pieces.push(match[1] === "fcf" ? gdtFramePiece(match[2]) : gdtSymbolPiece(match[2].trim().replace(/\s+/g, " ").replace(/^(?!datum ).*$/, (name) => name.toLowerCase())));
    at = match.index + match[0].length;
  }
  pieces.push(text.slice(at));
  const laid = pieces.filter((piece) => piece !== "").map((piece) => (typeof piece === "string"
    ? { width: gdtTextWidth(piece), height: 2, svg: gdtText(piece, 0, 1, 1, "start") } : piece));
  const height = Math.max(2, ...laid.map((piece) => piece.height));
  let x = 0;
  const svg = laid.map((piece) => {
    const placed = `<g transform="translate(${gdtNumber(x)},${gdtNumber((height - piece.height) / 2)})">${piece.svg}</g>`;
    x += piece.width + (piece.frame ? 0 : 0.12);
    return placed;
  }).join("");
  return { width: Math.max(0, x), height, svg, frame: laid.length === 1 && Boolean(laid[0].frame) };
}

// One symbol or frame inside a sentence. Something that can't be drawn stays as it was typed.
function gdtInline(mark) {
  let piece;
  try {
    piece = gdtLine(mark);
  } catch {
    return gdtEscape(mark);
  }
  const edge = 0.1;
  const words = mark.replace(/^\[(fcf|gdt):\s*|\]$/g, "").replaceAll("|", ",");
  const em = 0.72; // So a symbol's letters are as tall as the sentence's capitals.
  return `<svg class="gdt" data-gdt="${gdtEscape(words)}" role="img" aria-label="${gdtEscape(words)}" viewBox="${-edge} ${-edge} ${gdtNumber(piece.width + 2 * edge)} ${gdtNumber(piece.height + 2 * edge)}" `
    + `style="width:${gdtNumber((piece.width + 2 * edge) * em)}em;height:${gdtNumber((piece.height + 2 * edge) * em)}em" fill="none" stroke="currentColor" stroke-width="${GDT_LINE}" stroke-linejoin="round">${piece.svg}</svg>`;
}

// --- Part drawings ---------------------------------------------------------------

const GDT_STYLES = {
  visible: [0.16, null], thin: [0.07, null], hidden: [0.1, [0.9, 0.45]], center: [0.07, [3, 0.5, 0.7, 0.5]], phantom: [0.07, [3, 0.5, 0.7, 0.5, 0.7, 0.5]],
};
let gdtDrawings = 0;

function gdtDrawing(figure) {
  const [width, height] = figure.size;
  // Letters stay readable however large the part is, so their height follows the drawing's.
  const h = Math.max(width, height * 1.3) / 44;
  const hatch = `gdt-hatch-${gdtDrawings += 1}`;
  const box = { left: 0, top: 0, right: width, bottom: height };
  const out = [];
  const grow = (x, y) => {
    box.left = Math.min(box.left, x);
    box.top = Math.min(box.top, y);
    box.right = Math.max(box.right, x);
    box.bottom = Math.max(box.bottom, y);
  };
  const pen = (style, more = {}) => {
    const [weight, dashes] = GDT_STYLES[style];
    return `stroke-width="${gdtNumber(weight * h)}"${dashes ? ` stroke-dasharray="${dashes.map((d) => gdtNumber(d * h)).join(" ")}"` : ""}${more.hatch ? ` fill="url(#${hatch})"` : ""}`;
  };
  const line = (x1, y1, x2, y2, style = "thin") => {
    grow(x1, y1);
    grow(x2, y2);
    out.push(`<line x1="${gdtNumber(x1)}" y1="${gdtNumber(y1)}" x2="${gdtNumber(x2)}" y2="${gdtNumber(y2)}" ${pen(style)}/>`);
  };
  const arrow = (x, y, angle) => out.push(gdtArrow(x, y, angle, 1.1 * h, 0.42 * h));
  const piece = (laid, x, y) => {
    grow(x, y);
    grow(x + laid.width * h, y + laid.height * h);
    out.push(`<g transform="translate(${gdtNumber(x)},${gdtNumber(y)}) scale(${gdtNumber(h)})" stroke-width="${GDT_LINE}">${laid.svg}</g>`);
  };
  // Lines of text with frames under them, and a datum symbol hanging from the last. Returns its size in drawing units.
  const stack = (texts, datum, boxed) => {
    const laid = texts.map(gdtLine);
    if (boxed) {
      const inside = laid[0];
      laid[0] = { width: inside.width + 0.8, height: 2.1, frame: true,
        svg: `<g transform="translate(.4,.05)">${inside.svg}</g>` + gdtPath(`M0,.1 H${gdtNumber(inside.width + 0.8)} V2 H0 Z`) };
    }
    if (datum) laid.push({ ...gdtDatumPiece(datum), hangs: true });
    let y = 0;
    const placed = laid.map((each, index) => {
      // Frames touch each other, and a datum symbol sits on what it hangs from.
      if (index && !(each.hangs || (each.frame && laid[index - 1].frame))) y += 0.15;
      const spot = { each, y };
      y += each.height;
      return spot;
    });
    return { width: Math.max(...laid.map((each) => each.width)) * h, height: y * h, first: laid[0].height * h,
      draw: (x, top) => placed.forEach((spot) => piece(spot.each, x + (spot.each.hangs ? 0.6 * h : 0), top + spot.y * h)) };
  };

  for (const item of figure.items) {
    if (item.line) line(...item.line, item.style);
    else if (item.rect) {
      const [x, y, w, t] = item.rect;
      grow(x, y);
      grow(x + w, y + t);
      out.push(`<rect x="${x}" y="${y}" width="${w}" height="${t}" ${pen(item.style, item)}/>`);
    } else if (item.circle) {
      const [x, y, r] = item.circle;
      grow(x - r, y - r);
      grow(x + r, y + r);
      out.push(`<circle cx="${x}" cy="${y}" r="${r}" ${pen(item.style, item)}/>`);
    } else if (item.arc) {
      const [x, y, r, from, to] = item.arc;
      const at = (degrees) => [x + r * Math.cos((degrees * Math.PI) / 180), y + r * Math.sin((degrees * Math.PI) / 180)];
      const [a, b] = [at(from), at(to)];
      const sweep = (((to - from) % 360) + 360) % 360;
      grow(...a);
      grow(...b);
      out.push(gdtPath(`M${a.map(gdtNumber)} A${r},${r} 0 ${sweep > 180 ? 1 : 0} 1 ${b.map(gdtNumber)}`, pen(item.style, item)));
    } else if (item.path) {
      item.path.forEach((point) => grow(...point));
      out.push(gdtPath(`M${item.path.map((point) => point.join(",")).join(" L")}${item.closed ? " Z" : ""}`, pen(item.style, item)));
    } else if (item.center) {
      const [x, y, r] = item.center;
      const reach = r + 1.2 * h;
      for (const [dx, dy] of [[1, 0], [0, 1]]) {
        const dash = Math.min(0.5 * h, r / 3);
        line(x - dx * dash, y - dy * dash, x + dx * dash, y + dy * dash);
        for (const sign of [-1, 1]) line(x + sign * dx * 1.8 * dash, y + sign * dy * 1.8 * dash, x + sign * dx * reach, y + sign * dy * reach);
      }
    } else if (item.dim) {
      const flat = item.dim === "x";
      const ends = [item.from, item.to].sort((a, b) => (flat ? a[0] - b[0] : a[1] - b[1]));
      const at = (along, across) => (flat ? [along, across] : [across, along]);
      const [start, stop] = ends.map((point) => (flat ? point[0] : point[1]));
      for (const point of ends) {
        const [along, across] = flat ? point : [point[1], point[0]];
        const way = Math.sign(item.at - across);
        if (way) line(...at(along, across + way * 0.5 * h), ...at(along, item.at + way * 0.8 * h));
      }
      const words = stack([item.text, ...(item.lines || [])], item.datum, item.basic);
      const needed = flat ? words.width : words.first;
      const inside = stop - start > needed + 4 * h;
      const middle = (start + stop) / 2;
      if (inside) {
        line(...at(start, item.at), ...at(middle - needed / 2 - 0.4 * h, item.at));
        line(...at(middle + needed / 2 + 0.4 * h, item.at), ...at(stop, item.at));
        arrow(...at(start, item.at), flat ? 180 : 270);
        arrow(...at(stop, item.at), flat ? 0 : 90);
      } else {
        line(...at(start - 2.4 * h, item.at), ...at(start, item.at));
        line(...at(stop, item.at), ...at(stop + 2.4 * h, item.at));
        arrow(...at(start, item.at), flat ? 0 : 90);
        arrow(...at(stop, item.at), flat ? 180 : 270);
      }
      if (flat) words.draw(inside ? middle - words.width / 2 : stop + 2.8 * h, item.at - words.first / 2);
      else if (inside) words.draw(item.at - words.width / 2, middle - words.first / 2);
      else words.draw(item.at - words.width / 2, stop + 2.8 * h);
    } else if (item.angle) {
      const [x, y, r, from, to] = item.angle;
      const at = (degrees, reach = r) => [x + reach * Math.cos((degrees * Math.PI) / 180), y + reach * Math.sin((degrees * Math.PI) / 180)];
      const words = stack([item.text], "", item.basic);
      out.push(gdtPath(`M${at(from).map(gdtNumber)} A${r},${r} 0 0 1 ${at(to).map(gdtNumber)}`, pen("thin")));
      arrow(...at(from), from - 90);
      arrow(...at(to), to + 90);
      const [tx, ty] = at((from + to) / 2, r + 0.8 * h + words.width / 2);
      words.draw(tx - words.width / 2, ty - words.height / 2);
    } else if (item.leader) {
      const [tx, ty] = item.leader;
      const [x, y] = item.to;
      const right = x >= tx;
      const words = stack(item.lines, item.datum, false);
      const elbow = x - (right ? 1 : -1) * 1.2 * h;
      line(tx, ty, elbow, y);
      line(elbow, y, x, y);
      if (item.dot) out.push(`<circle cx="${tx}" cy="${ty}" r="${gdtNumber(0.25 * h)}" fill="currentColor" stroke="none"/>`);
      else arrow(tx, ty, (Math.atan2(ty - y, tx - elbow) * 180) / Math.PI);
      if (item.all_around || item.all_over) out.push(`<circle cx="${gdtNumber(elbow)}" cy="${y}" r="${gdtNumber(0.45 * h)}" ${pen("thin")}/>`);
      if (item.all_over) out.push(`<circle cx="${gdtNumber(elbow)}" cy="${y}" r="${gdtNumber(0.75 * h)}" ${pen("thin")}/>`);
      words.draw(right ? x + 0.3 * h : x - 0.3 * h - words.width, y - words.first / 2);
    } else if (item.datum) {
      const [x, y] = item.at;
      const [dx, dy] = { down: [0, 1], up: [0, -1], right: [1, 0], left: [-1, 0] }[item.side];
      const tip = [x + dx * h, y + dy * h];
      const base = [dy * 0.6 * h, dx * 0.6 * h];
      out.push(`<polygon points="${x + base[0]},${y + base[1]} ${x - base[0]},${y - base[1]} ${tip.join(",")}" fill="currentColor" stroke="none"/>`);
      const end = [x + dx * 2.6 * h, y + dy * 2.6 * h];
      line(...tip, ...end);
      const letter = gdtCell(item.datum);
      const wide = letter.width;
      const left = end[0] + (dx < 0 ? -wide * h : dx > 0 ? 0 : (-wide * h) / 2);
      const top = end[1] + (dy < 0 ? -2 * h : dy > 0 ? 0 : -h);
      piece({ width: wide, height: 2, svg: gdtPath(`M0,0 H${gdtNumber(wide)} V2 H0 Z`) + gdtText(item.datum, wide / 2, 1) }, left, top);
    } else if (item.frame) piece(gdtFramePiece(item.frame), ...item.at);
    else if (item.label) {
      const [x, y] = item.at;
      piece({ width: 2.4, height: 2.4, svg: gdtCircle(1.2, 1.2, 1.15, 'fill="var(--panel)"') + gdtText(item.label, 1.2, 1.2) }, x - 1.2 * h, y - 1.2 * h);
    } else if (item.text) {
      const laid = gdtLine(item.text);
      piece(laid, item.at[0] - (laid.width * h) / 2, item.at[1] - (laid.height * h) / 2);
    }
  }
  const edge = h;
  const view = [box.left - edge, box.top - edge, box.right - box.left + 2 * edge, box.bottom - box.top + 2 * edge];
  const holder = document.createElement("div");
  holder.className = "gdt-drawing";
  holder.innerHTML = `<svg role="img" aria-label="${gdtEscape(figure.alt)}" viewBox="${view.map(gdtNumber).join(" ")}" style="max-width:${gdtNumber((view[2] / h) * 11)}px" fill="none" stroke="currentColor" stroke-linejoin="round">`
    + `<defs><pattern id="${hatch}" patternUnits="userSpaceOnUse" width="${gdtNumber(0.9 * h)}" height="${gdtNumber(0.9 * h)}" patternTransform="rotate(45)">`
    + `<line x1="0" y1="0" x2="0" y2="${gdtNumber(0.9 * h)}" stroke="currentColor" stroke-width="${gdtNumber(0.08 * h)}"/></pattern></defs>${out.join("")}</svg>`;
  return holder;
}
