"use client";

import React from "react";

/**
 * Geometric Mint-Teal Radar Core SVG (Hero Center Visual)
 * Pure abstract cybersecurity telemetry — zero human imagery.
 */
export function GeometricRadarCore() {
  return (
    <div className="mx-auto flex w-full max-w-[360px] flex-col items-center gap-3">
      <div className="relative flex aspect-square w-full items-center justify-center">
        {/* Subtle architectural grid backdrop */}
        <div
          className="pointer-events-none absolute inset-4 rounded-full border border-[#3B4A45]/60 bg-[#0C0F10]/80"
          style={{
            backgroundImage:
              "radial-gradient(circle at center, rgba(79,255,220,0.08) 0%, rgba(17,20,21,0) 68%)",
          }}
        />

      <svg
        viewBox="0 0 360 360"
        className="relative z-10 h-full w-full"
        role="img"
        aria-label="Visualisasi Inti Radar Geometris JUDOL RADAR"
      >
        <defs>
          <radialGradient id="radarCoreGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#4FFFDC" stopOpacity="0.28" />
            <stop offset="55%" stopColor="#14E2C0" stopOpacity="0.06" />
            <stop offset="100%" stopColor="#111415" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="radarSweepGrad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#4FFFDC" stopOpacity="0.45" />
            <stop offset="100%" stopColor="#14E2C0" stopOpacity="0" />
          </linearGradient>
        </defs>

        {/* Core ambient radial */}
        <circle cx="180" cy="180" r="150" fill="url(#radarCoreGlow)" />

        {/* Outer calibrated rings */}
        <circle
          cx="180"
          cy="180"
          r="158"
          fill="none"
          stroke="#3B4A45"
          strokeWidth="1"
          strokeDasharray="4 6"
        />
        <circle cx="180" cy="180" r="130" fill="none" stroke="#3B4A45" strokeWidth="1" />
        <circle
          cx="180"
          cy="180"
          r="94"
          fill="none"
          stroke="#3B4A45"
          strokeWidth="1"
          strokeDasharray="2 4"
        />
        <circle cx="180" cy="180" r="56" fill="none" stroke="#4FFFDC" strokeOpacity="0.35" strokeWidth="1" />

        {/* Crosshair axes */}
        <line x1="20" y1="180" x2="340" y2="180" stroke="#3B4A45" strokeWidth="1" strokeOpacity="0.65" />
        <line x1="180" y1="20" x2="180" y2="340" stroke="#3B4A45" strokeWidth="1" strokeOpacity="0.65" />
        <line x1="68" y1="68" x2="292" y2="292" stroke="#3B4A45" strokeWidth="0.75" strokeOpacity="0.4" />
        <line x1="292" y1="68" x2="68" y2="292" stroke="#3B4A45" strokeWidth="0.75" strokeOpacity="0.4" />

        {/* Rotating radar sweep sector */}
        <g>
          <animateTransform
            attributeName="transform"
            type="rotate"
            from="0 180 180"
            to="360 180 180"
            dur="9s"
            repeatCount="indefinite"
          />
          <path
            d="M 180 180 L 180 50 A 130 130 0 0 1 292 115 Z"
            fill="url(#radarSweepGrad)"
            opacity="0.65"
          />
          <line
            x1="180"
            y1="180"
            x2="180"
            y2="50"
            stroke="#4FFFDC"
            strokeWidth="1.5"
            strokeOpacity="0.9"
          />
        </g>

        {/* Geometric Hexagonal Core */}
        <polygon
          points="180,144 211,162 211,198 180,216 149,198 149,162"
          fill="#191C1D"
          stroke="#4FFFDC"
          strokeWidth="1.5"
        />
        <polygon
          points="180,158 199,169 199,191 180,202 161,191 161,169"
          fill="#4FFFDC"
          fillOpacity="0.14"
          stroke="#14E2C0"
          strokeWidth="1"
        />
        <circle cx="180" cy="180" r="5" fill="#4FFFDC" />

        {/* Threat & Signal Blips */}
        {/* High-risk signal (Red) */}
        <g>
          <circle cx="242" cy="118" r="9" fill="#FFB2B7" fillOpacity="0.15">
            <animate attributeName="r" values="6;13;6" dur="2.4s" repeatCount="indefinite" />
            <animate attributeName="opacity" values="0.6;0.1;0.6" dur="2.4s" repeatCount="indefinite" />
          </circle>
          <circle cx="242" cy="118" r="3.5" fill="#FFB2B7" />
          <line x1="246" y1="114" x2="270" y2="96" stroke="#FFB2B7" strokeWidth="0.75" strokeOpacity="0.7" />
          <text x="274" y="94" fill="#FFB2B7" fontSize="8" fontFamily="Space Mono, monospace">
            R:94
          </text>
        </g>

        {/* Investigate signal (Amber) */}
        <g>
          <circle cx="114" cy="126" r="7" fill="#FFB95F" fillOpacity="0.18" />
          <circle cx="114" cy="126" r="3" fill="#FFB95F" />
          <line x1="110" y1="122" x2="84" y2="104" stroke="#FFB95F" strokeWidth="0.75" strokeOpacity="0.7" />
          <text x="58" y="102" fill="#FFB95F" fontSize="8" fontFamily="Space Mono, monospace">
            INV
          </text>
        </g>

        {/* Verified signal (Green) */}
        <g>
          <circle cx="236" cy="242" r="7" fill="#80FF9A" fillOpacity="0.16" />
          <circle cx="236" cy="242" r="3" fill="#80FF9A" />
          <line x1="240" y1="246" x2="264" y2="262" stroke="#80FF9A" strokeWidth="0.75" strokeOpacity="0.7" />
          <text x="268" y="266" fill="#80FF9A" fontSize="8" fontFamily="Space Mono, monospace">
            REV
          </text>
        </g>

        {/* Telemetry node (Mint) */}
        <circle cx="122" cy="238" r="3" fill="#4FFFDC" />
        <circle cx="180" cy="86" r="2.5" fill="#4FFFDC" />
        <circle cx="274" cy="180" r="2.5" fill="#4FFFDC" />

        {/* Corner Cardinal Degree Labels */}
        <text x="172" y="15" fill="#84948E" fontSize="8" fontFamily="Space Mono, monospace">
          000°
        </text>
        <text x="172" y="354" fill="#84948E" fontSize="8" fontFamily="Space Mono, monospace">
          180°
        </text>
        <text x="336" y="183" fill="#84948E" fontSize="8" fontFamily="Space Mono, monospace">
          090°
        </text>
        <text x="2" y="183" fill="#84948E" fontSize="8" fontFamily="Space Mono, monospace">
          270°
        </text>
      </svg>
      </div>

      {/* Bottom Telemetry Caption */}
      <div className="whitespace-nowrap rounded-full border border-[#3B4A45] bg-[#0C0F10] px-3 py-1 font-mono text-[10px] tracking-widest text-[#4FFFDC]">
        CORE RADAR • 7 ADAPTERS SYNCED
      </div>
    </div>
  );
}

/**
 * Holographic Threat Globe SVG ("SATU DUNIA ANCAMAN SATU PANDANGAN JELAS")
 */
export function HolographicThreatGlobe() {
  return (
    <div className="relative flex items-center justify-center overflow-hidden rounded-[6px] border border-[#3B4A45] bg-[#0C0F10] p-4">
      <svg
        viewBox="0 0 380 280"
        className="h-auto w-full max-w-[380px]"
        role="img"
        aria-label="Globe Jaringan Ancaman Holografis"
      >
        <defs>
          <radialGradient id="globeWash" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#4FFFDC" stopOpacity="0.16" />
            <stop offset="70%" stopColor="#14E2C0" stopOpacity="0.03" />
            <stop offset="100%" stopColor="#0C0F10" stopOpacity="0" />
          </radialGradient>
        </defs>

        {/* Subtle background grid */}
        <path
          d="M 0 70 H 380 M 0 140 H 380 M 0 210 H 380 M 95 0 V 280 M 190 0 V 280 M 285 0 V 280"
          stroke="#3B4A45"
          strokeOpacity="0.22"
          strokeWidth="1"
        />

        {/* Globe Glow */}
        <circle cx="190" cy="140" r="112" fill="url(#globeWash)" />

        {/* Outer sphere */}
        <circle cx="190" cy="140" r="102" fill="none" stroke="#4FFFDC" strokeOpacity="0.4" strokeWidth="1.25" />

        {/* Meridians */}
        <ellipse cx="190" cy="140" rx="34" ry="102" fill="none" stroke="#3B4A45" strokeWidth="1" />
        <ellipse cx="190" cy="140" rx="68" ry="102" fill="none" stroke="#3B4A45" strokeWidth="1" />
        <line x1="190" y1="38" x2="190" y2="242" stroke="#3B4A45" strokeWidth="1" />

        {/* Parallels */}
        <ellipse cx="190" cy="140" rx="102" ry="30" fill="none" stroke="#3B4A45" strokeWidth="1" />
        <ellipse cx="190" cy="140" rx="92" ry="64" fill="none" stroke="#3B4A45" strokeWidth="0.9" strokeDasharray="3 4" />
        <line x1="88" y1="140" x2="292" y2="140" stroke="#3B4A45" strokeWidth="1" />

        {/* Orbital ASN & Infrastructure Arcs */}
        <path
          d="M 122 108 Q 190 48 262 122"
          fill="none"
          stroke="#4FFFDC"
          strokeWidth="1.4"
          strokeDasharray="4 4"
        />
        <path
          d="M 134 182 Q 200 130 258 158"
          fill="none"
          stroke="#FFB2B7"
          strokeWidth="1.3"
          strokeDasharray="3 3"
        />
        <path
          d="M 118 148 Q 170 205 244 188"
          fill="none"
          stroke="#FFB95F"
          strokeWidth="1.1"
          strokeDasharray="3 4"
        />

        {/* Nodes on Globe */}
        <circle cx="122" cy="108" r="4" fill="#4FFFDC" />
        <circle cx="262" cy="122" r="4.5" fill="#FFB2B7" />
        <circle cx="262" cy="122" r="9" fill="#FFB2B7" fillOpacity="0.18" />
        <circle cx="134" cy="182" r="3.5" fill="#80FF9A" />
        <circle cx="258" cy="158" r="3.5" fill="#FFB95F" />
        <circle cx="244" cy="188" r="3.5" fill="#4FFFDC" />
        <circle cx="190" cy="106" r="3" fill="#80FF9A" />

        {/* HUD Annotations */}
        <text x="14" y="24" fill="#4FFFDC" fontSize="9" fontFamily="Space Mono, monospace">
          ASN / INFRA TOPOLOGY
        </text>
        <text x="14" y="38" fill="#84948E" fontSize="8" fontFamily="Space Mono, monospace">
          DNS • TLS • RDAP • SHARED-IP
        </text>
        <text x="276" y="264" fill="#80FF9A" fontSize="8" fontFamily="Space Mono, monospace">
          LIVE GRAPH: OK
        </text>
      </svg>
    </div>
  );
}

/**
 * Server & Worker Telemetry Visualization SVG
 */
export function ServerTelemetryVisual() {
  const workers = [
    { id: "WRK-01", task: "HTTP/DOM CRAWLER", load: 78, status: "#80FF9A" },
    { id: "WRK-02", task: "PLAYWRIGHT SNAPSHOT", load: 64, status: "#4FFFDC" },
    { id: "WRK-03", task: "AI RISK CLASSIFIER", load: 91, status: "#4FFFDC" },
    { id: "WRK-04", task: "INFRA GRAPH / RDAP", load: 42, status: "#FFB95F" },
  ];

  return (
    <div className="rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-4">
      <div className="mb-3 flex items-center justify-between border-b border-[#3B4A45]/70 pb-2.5">
        <div className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
          CLUSTER TELEMETRY • 4 WORKER NODES
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[#80FF9A]/45 bg-[#80FF9A]/10 px-2 py-0.5 font-mono text-[10px] font-bold text-[#80FF9A]">
          <span className="h-1.5 w-1.5 rounded-full bg-[#80FF9A]" />
          ONLINE
        </span>
      </div>

      <div className="space-y-2.5">
        {workers.map((w) => (
          <div
            key={w.id}
            className="rounded-[4px] border border-[#3B4A45]/80 bg-[#1D2021] px-3 py-2"
          >
            <div className="flex items-center justify-between gap-2 font-mono text-[11px]">
              <div className="flex items-center gap-2">
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: w.status }}
                />
                <span className="font-bold text-[#E1E3E4]">{w.id}</span>
                <span className="text-[10px] text-[#84948E]">{w.task}</span>
              </div>
              <span className="tabular-nums text-[#4FFFDC]">{w.load}%</span>
            </div>
            <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-[#0C0F10]">
              <div
                className="h-full rounded-full"
                style={{ width: `${w.load}%`, backgroundColor: w.status }}
              />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
