
export function smoothPathD(runPoints) {
  if (runPoints.length < 2) return "";
  let d = `M${runPoints[0].x},${runPoints[0].y} `;
  for (let i = 0; i < runPoints.length - 1; i++) {
    const p0 = runPoints[i - 1] || runPoints[i];
    const p1 = runPoints[i];
    const p2 = runPoints[i + 1];
    const p3 = runPoints[i + 2] || p2;
    const c1x = p1.x + (p2.x - p0.x) / 6, c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6, c2y = p2.y - (p3.y - p1.y) / 6;
    d += `C${c1x},${c1y} ${c2x},${c2y} ${p2.x},${p2.y} `;
  }
  return d.trim();
}


export function toRuns(values, xFor, yFor) {
  const runs = [];
  let current = [];
  values.forEach((v, i) => {
    if (v == null) {
      if (current.length) runs.push(current);
      current = [];
      return;
    }
    current.push({ x: xFor(i), y: yFor(v) });
  });
  if (current.length) runs.push(current);
  return runs;
}
