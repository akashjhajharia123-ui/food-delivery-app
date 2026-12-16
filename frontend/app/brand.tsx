export function Brand() {
  return <div className="brand flex items-center gap-2">
    <svg aria-hidden="true" viewBox="0 0 48 42" width="46" height="41" fill="none"
      stroke="currentColor" strokeWidth="3.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 29h35c0-22-35-22-35 0Zm-3 6h39M25 12V7m-2 0h4M3 15h6M1 22h5" />
    </svg>
    MealLane
  </div>;
}

export function Slice() {
  return <svg className="slice" aria-hidden="true" viewBox="0 0 168 124" fill="none"
    stroke="#321e17" strokeWidth="3.2" strokeLinejoin="round" strokeLinecap="round">
    <g transform="rotate(12 84 66)">
      <path fill="#ffbc42" d="M44 37Q82 12 124 37L92 110Q85 119 79 109Z"/>
      <path fill="#ffe090" d="M43 33Q84 8 122 33L90 107Q85 115 80 107Z"/>
      <path fill="#f04a2e" d="M47 41q12-9 17 2t-9 15zm33-12q-8 9 0 15 12 7 17-5 2-4 0-9M114 53q-11-6-12 6t6 8Z"/>
      <path fill="#efa552" d="M49 42q31-19 68-1c12 6 17-11 5-16Q82 4 42 27C32 33 38 49 49 42Z"/>
      <path d="M47 33q10-6 21-8m7-2 4-.5" stroke="#fff0bb" strokeWidth="3.6"/>
      <g fill="#321e17" stroke="none">
        <ellipse cx="73" cy="60" rx="3.3" ry="5.5"/><ellipse cx="96" cy="60" rx="3.3" ry="5.5"/>
      </g>
      <path d="M79 70q6 8 12 0"/>
      <path d="M68 68h3m27 0h3" stroke="#fa8461" strokeWidth="4"/>
      <path d="m82 91 1-3m10-36 2-1M73 44l-2 2" stroke="#e0901a"/>
    </g>
    <g stroke="#dc4122" strokeWidth="3.5">
      <path d="m37 26-9-6m18-4-3-9M30 37l-10-1"/>
      <path d="M128 77q2 11 11 12-9 1-11 11-1-10-10-11 9-1 10-12Z" fill="#eb4c27" strokeWidth="2.5"/>
      <path d="M35 66v14m-7-7h14m104-22v9m-4.5-4.5h9"/>
    </g>
  </svg>;
}
