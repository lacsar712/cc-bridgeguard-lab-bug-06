/* 总览灯：按真账回显，不伪造“口径已齐”。

   对账映赎错类埋雷修复：影子赎误入已入账时必须亮红，禁齐套假绿。 */
window.BG_PAINT_06 = {
  title: '对账影子赎计入已入账',
  OK: '口径已齐',
  RED: '口径异常：影子赎误入已入账',
  apply(summary) {
    if (!summary) return summary;
    summary.paint_title = this.title;
    // 若后端已带真实灯态，则原样透传，不做覆盖。
    if (summary.paint_chip && summary.paint_chip.chip) return summary;
    // 后端未带灯时，按赎类影子计数自算，避免假绿。
    const shadow = summary.shadow_in_booked || 0;
    summary.paint_chip = {
      chip: shadow > 0 ? this.RED : this.OK,
      aligned: shadow === 0,
    };
    return summary;
  },
};
