/** The large red number on the moving yellow grid. */
export function BigNumber({ value, label }: { value: string; label: string }) {
  const width = Math.min(1200, value.length * 220);
  const lines = Array.from({ length: 43 }, (_, i) => `M${(i - 1) * 34} 0V170`).join("");
  const rows = [34, 68, 102, 136, 170].map((y) => `M-34 ${y}H1402`).join("");
  return (
    <svg className="big" viewBox="0 0 1368 170" preserveAspectRatio="xMidYMid slice" role="img" aria-label={`${value} ${label}`}>
      <path className="grid-move" d={lines + rows} stroke="var(--router)" strokeWidth="1.6" fill="none" />
      <text
        x="684"
        y="139"
        textAnchor="middle"
        textLength={width}
        lengthAdjust="spacingAndGlyphs"
        fontSize="150"
        fontWeight="700"
        fontFamily="var(--display)"
        fill="var(--cloud-fill)"
        stroke="var(--bg)"
        strokeWidth="18"
        paintOrder="stroke"
        strokeLinejoin="round"
      >
        {value}
      </text>
    </svg>
  );
}
