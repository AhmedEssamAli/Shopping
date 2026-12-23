"""Icons, drawn as inline SVG: buttons and settings, one per kind of item, and a coloured mark per shop.

The paths are from Lucide 1.96 (https://lucide.dev), ISC License, Copyright (c) 2026 Lucide Icons and Contributors;
parts derive from Feather, MIT License, Copyright (c) 2013-present Cole Bemis. Permission to use, copy, modify and
distribute them is granted with this notice. They come "as is", without warranty.
"""
from __future__ import annotations

import re
import zlib
from html import escape

PATHS = {
    "shopping-basket": "<path d='m15 11-1 9'/><path d='m19 11-4-7'/><path d='M2 11h20'/><path d='m3.5 11 1.6 7.4a2 2 0 0 0 2 1.6h9.8a2 2 0 0 0 2-1.6l1.7-7.4'/><path d='M4.5 15.5h15'/><path d='m5 11 4-7'/><path d='m9 11 1 9'/>",
    "list-checks": "<path d='M13 5h8'/><path d='M13 12h8'/><path d='M13 19h8'/><path d='m3 17 2 2 4-4'/><path d='m3 7 2 2 4-4'/>",
    "receipt-text": "<path d='M13 16H8'/><path d='M14 8H8'/><path d='M16 12H8'/><path d='M4 3a1 1 0 0 1 1-1 1.3 1.3 0 0 1 .7.2l.933.6a1.3 1.3 0 0 0 1.4 0l.934-.6a1.3 1.3 0 0 1 1.4 0l.933.6a1.3 1.3 0 0 0 1.4 0l.933-.6a1.3 1.3 0 0 1 1.4 0l.934.6a1.3 1.3 0 0 0 1.4 0l.933-.6A1.3 1.3 0 0 1 19 2a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1 1.3 1.3 0 0 1-.7-.2l-.933-.6a1.3 1.3 0 0 0-1.4 0l-.934.6a1.3 1.3 0 0 1-1.4 0l-.933-.6a1.3 1.3 0 0 0-1.4 0l-.933.6a1.3 1.3 0 0 1-1.4 0l-.934-.6a1.3 1.3 0 0 0-1.4 0l-.933.6a1.3 1.3 0 0 1-.7.2 1 1 0 0 1-1-1z'/>",
    "trending-down": "<path d='M16 17h6v-6'/><path d='m22 17-8.5-8.5-5 5L2 7'/>",
    "settings-2": "<path d='M14 17H5'/><path d='M19 7h-9'/><circle cx='17' cy='17' r='3'/><circle cx='7' cy='7' r='3'/>",
    "search": "<path d='m21 21-4.34-4.34'/><circle cx='11' cy='11' r='8'/>",
    "plus": "<path d='M5 12h14'/><path d='M12 5v14'/>",
    "minus": "<path d='M5 12h14'/>",
    "trash-2": "<path d='M10 11v6'/><path d='M14 11v6'/><path d='M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6'/><path d='M3 6h18'/><path d='M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2'/>",
    "check": "<path d='M20 6 9 17l-5-5'/>",
    "chevron-down": "<path d='m6 9 6 6 6-6'/>",
    "map-pin": "<path d='M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0'/><circle cx='12' cy='10' r='3'/>",
    "smartphone": "<rect x='6' y='2' width='12' height='20' rx='2' ry='2'/><path d='M12 18h.01'/>",
    "bell": "<path d='M10.268 21a2 2 0 0 0 3.464 0'/><path d='M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326'/>",
    "monitor": "<rect width='20' height='14' x='2' y='3' rx='2'/><line x1='8' x2='16' y1='21' y2='21'/><line x1='12' x2='12' y1='17' y2='21'/>",
    "refresh-cw": "<path d='M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8'/><path d='M21 3v5h-5'/><path d='M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16'/><path d='M8 16H3v5'/>",
    "power": "<path d='M12 2v10'/><path d='M18.4 6.6a9 9 0 1 1-12.77.04'/>",
    "moon": "<path d='M20.985 12.486a9 9 0 1 1-9.473-9.472c.405-.022.617.46.402.803a6 6 0 0 0 8.268 8.268c.344-.215.825-.004.803.401'/>",
    "globe": "<circle cx='12' cy='12' r='10'/><path d='M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20'/><path d='M2 12h20'/>",
    "store": "<path d='M15 21v-5a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v5'/><path d='M17.774 10.31a1.12 1.12 0 0 0-1.549 0 2.5 2.5 0 0 1-3.451 0 1.12 1.12 0 0 0-1.548 0 2.5 2.5 0 0 1-3.452 0 1.12 1.12 0 0 0-1.549 0 2.5 2.5 0 0 1-3.77-3.248l2.889-4.184A2 2 0 0 1 7 2h10a2 2 0 0 1 1.653.873l2.895 4.192a2.5 2.5 0 0 1-3.774 3.244'/><path d='M4 10.95V19a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8.05'/>",
    "bike": "<path d='M12 17.5v-2.672a2 2 0 0 0-.586-1.414l-2.006-2.006a.5.5 0 0 1 .053-.754l3.116-2.337a.5.5 0 0 1 .716.123l1.113 1.67a2 2 0 0 0 1.664.89H17'/><circle cx='16' cy='5' r='1' fill='currentColor'/><circle cx='18.5' cy='17.5' r='3.5'/><circle cx='5.5' cy='17.5' r='3.5'/>",
    "tag": "<path d='M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z'/><circle cx='7.5' cy='7.5' r='.5' fill='currentColor'/>",
    "clock": "<circle cx='12' cy='12' r='10'/><path d='M12 6v6l4 2'/>",
    "circle-alert": "<circle cx='12' cy='12' r='10'/><line x1='12' x2='12' y1='8' y2='12'/><line x1='12' x2='12.01' y1='16' y2='16'/>",
    "triangle-alert": "<path d='m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3'/><path d='M12 9v4'/><path d='M12 17h.01'/>",
    "info": "<circle cx='12' cy='12' r='10'/><path d='M12 16v-4'/><path d='M12 8h.01'/>",
    "arrow-left": "<path d='m12 19-7-7 7-7'/><path d='M19 12H5'/>",
    "arrow-right-left": "<path d='m16 3 4 4-4 4'/><path d='M20 7H4'/><path d='m8 21-4-4 4-4'/><path d='M4 17h16'/>",
    "repeat-2": "<path d='m2 9 3-3 3 3'/><path d='M13 18H7a2 2 0 0 1-2-2V6'/><path d='m22 15-3 3-3-3'/><path d='M11 6h6a2 2 0 0 1 2 2v10'/>",
    "external-link": "<path d='M15 3h6v6'/><path d='M10 14 21 3'/><path d='M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6'/>",
    "copy": "<rect width='14' height='14' x='8' y='8' rx='2' ry='2'/><path d='M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2'/>",
    "shopping-cart": "<path d='m2.05 2.05 1.099-.028a1 1 0 0 1 1.008.815l2.69 14.347A1 1 0 0 0 7.83 18H18'/><path d='M4.563 5h16.435a1 1 0 0 1 .981 1.204l-1.026 6.226A2 2 0 0 1 18.962 14H6.25'/><circle cx='18' cy='20' r='2'/><circle cx='8' cy='20' r='2'/>",
    "undo-2": "<path d='M9 14 4 9l5-5'/><path d='M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5 5.5 5.5 0 0 1-5.5 5.5H11'/>",
    "save": "<path d='M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z'/><path d='M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7'/><path d='M7 3v4a1 1 0 0 0 1 1h7'/>",
    "download": "<path d='M12 15V3'/><path d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/><path d='m7 10 5 5 5-5'/>",
    "pencil": "<path d='M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z'/><path d='m15 5 4 4'/>",
    "x": "<path d='M18 6 6 18'/><path d='m6 6 12 12'/>",
    "piggy-bank": "<path d='M11 17h3v2a1 1 0 0 0 1 1h2a1 1 0 0 0 1-1v-3a3.16 3.16 0 0 0 2-2h1a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1h-1a5 5 0 0 0-2-4V3a4 4 0 0 0-3.2 1.6l-.3.4H11a6 6 0 0 0-6 6v1a5 5 0 0 0 2 4v3a1 1 0 0 0 1 1h2a1 1 0 0 0 1-1z'/><path d='M16 10h.01'/><path d='M2 8v1a2 2 0 0 0 2 2h1'/>",
    "wallet": "<path d='M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1'/><path d='M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4'/>",
    "circle-help": "<circle cx='12' cy='12' r='10'/><path d='M9 9.5a3 2.5 0 0 1 6 0c0 2-2 2-3 3.5'/><path d='M12 17h.01'/>",
    "ban": "<circle cx='12' cy='12' r='10'/><path d='M4.929 4.929 19.07 19.071'/>",
    "history": "<path d='M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8'/><path d='M3 3v5h5'/><path d='M12 7v5l4 2'/>",
    "sliders-horizontal": "<path d='M10 5H3'/><path d='M12 19H3'/><path d='M14 3v4'/><path d='M16 17v4'/><path d='M21 12h-9'/><path d='M21 19h-5'/><path d='M21 5h-7'/><path d='M8 10v4'/><path d='M8 12H3'/>",
    "bookmark": "<path d='M17 3a2 2 0 0 1 2 2v15a1 1 0 0 1-1.496.868l-4.512-2.578a2 2 0 0 0-1.984 0l-4.512 2.578A1 1 0 0 1 5 20V5a2 2 0 0 1 2-2z'/>",
    "layers": "<path d='M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z'/><path d='M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12'/><path d='M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17'/>",
    "ruler": "<path d='M21.3 15.3a2.4 2.4 0 0 1 0 3.4l-2.6 2.6a2.4 2.4 0 0 1-3.4 0L2.7 8.7a2.41 2.41 0 0 1 0-3.4l2.6-2.6a2.41 2.41 0 0 1 3.4 0Z'/><path d='m14.5 12.5 2-2'/><path d='m11.5 9.5 2-2'/><path d='m8.5 6.5 2-2'/><path d='m17.5 15.5 2-2'/>",
    "badge-check": "<path d='M3.85 8.62a4 4 0 0 1 4.78-4.77 4 4 0 0 1 6.74 0 4 4 0 0 1 4.78 4.78 4 4 0 0 1 0 6.74 4 4 0 0 1-4.77 4.78 4 4 0 0 1-6.75 0 4 4 0 0 1-4.78-4.77 4 4 0 0 1 0-6.76'/><path d='m16 9-5.5 5.5L8 12'/>",
    "package": "<path d='M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z'/><path d='M12 22V12'/><polyline points='3.29 7 12 12 20.71 7'/><path d='m7.5 4.27 9 5.15'/>",
    "truck": "<path d='M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2'/><path d='M15 18H9'/><path d='M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14'/><circle cx='17' cy='18' r='2'/><circle cx='7' cy='18' r='2'/>",
    "camera": "<path d='M13.997 4a2 2 0 0 1 1.76 1.05l.486.9A2 2 0 0 0 18.003 7H20a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h1.997a2 2 0 0 0 1.759-1.048l.489-.904A2 2 0 0 1 10.004 4z'/><circle cx='12' cy='13' r='3'/>",
    "eye": "<path d='M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0'/><circle cx='12' cy='12' r='3'/>",
    "play": "<path d='M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z'/>",
    "house": "<path d='M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8'/><path d='M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'/>",
    "milk": "<path d='M8 2h8'/><path d='M9 2v2.789a4 4 0 0 1-.672 2.219l-.656.984A4 4 0 0 0 7 10.212V20a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2v-9.789a4 4 0 0 0-.672-2.219l-.656-.984A4 4 0 0 1 15 4.788V2'/><path d='M7 15a6.47 6.47 0 0 1 5 0 6.47 6.47 0 0 0 5 0'/>",
    "egg": "<path d='M12 2C8 2 4 8 4 14a8 8 0 0 0 16 0c0-6-4-12-8-12'/>",
    "wheat": "<path d='M2 22 16 8'/><path d='M3.47 12.53 5 11l1.53 1.53a3.5 3.5 0 0 1 0 4.94L5 19l-1.53-1.53a3.5 3.5 0 0 1 0-4.94'/><path d='M7.47 8.53 9 7l1.53 1.53a3.5 3.5 0 0 1 0 4.94L9 15l-1.53-1.53a3.5 3.5 0 0 1 0-4.94'/><path d='M11.47 4.53 13 3l1.53 1.53a3.5 3.5 0 0 1 0 4.94L13 11l-1.53-1.53a3.5 3.5 0 0 1 0-4.94'/><path d='M20 2h2v2a4 4 0 0 1-4 4h-2V6a4 4 0 0 1 4-4'/><path d='M11.47 17.47 13 19l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L5 19l1.53-1.53a3.5 3.5 0 0 1 4.94 0'/><path d='M15.47 13.47 17 15l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L9 15l1.53-1.53a3.5 3.5 0 0 1 4.94 0'/><path d='M19.47 9.47 21 11l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L13 11l1.53-1.53a3.5 3.5 0 0 1 4.94 0'/>",
    "coffee": "<path d='M10 2v2'/><path d='M14 2v2'/><path d='M16 8a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1'/><path d='M6 2v2'/>",
    "fish": "<path d='M6.5 12c.94-3.46 4.94-6 8.5-6s6.06 2.54 7 6c-.94 3.47-3.44 6-7 6s-7.56-2.53-8.5-6'/><path d='M18 12v.5'/><path d='M16 17.93a9.77 9.77 0 0 1 0-11.86'/><path d='M7 10.67C7 8 5.58 5.97 2.73 5.5c-1 1.5-1 5 .23 6.5-1.24 1.5-1.24 5-.23 6.5C5.58 18.03 7 16 7 13.33'/><path d='M10.46 7.26C10.2 5.88 9.17 4.24 8 3h5.8a2 2 0 0 1 1.98 1.67l.23 1.4'/><path d='m16.01 17.93-.23 1.4A2 2 0 0 1 13.8 21H9.5a5.96 5.96 0 0 0 1.49-3.98'/>",
    "beef": "<path d='M16.4 13.7A6.5 6.5 0 1 0 6.28 6.6c-1.1 3.13-.78 3.9-3.18 6.08A3 3 0 0 0 5 18c4 0 8.4-1.8 11.4-4.3'/><path d='m18.5 6 1.754 3.5a6.48 6.48 0 0 1-1.854 8.2C15.4 20.2 11 22 7 22a3 3 0 0 1-2.68-1.66L2.4 16.5'/><circle cx='12.5' cy='8.5' r='2.5'/>",
    "apple": "<path d='M12 6.528V3a1 1 0 0 1 1-1'/><path d='M18.237 21A15 15 0 0 0 22 11a6 6 0 0 0-10-4.472A6 6 0 0 0 2 11a15.1 15.1 0 0 0 3.763 10 3 3 0 0 0 3.648.648 5.5 5.5 0 0 1 5.178 0A3 3 0 0 0 18.237 21'/>",
    "droplets": "<path d='M7 16.3c2.2 0 4-1.83 4-4.05 0-1.16-.57-2.26-1.71-3.19S7.29 6.75 7 5.3c-.29 1.45-1.14 2.84-2.29 3.76S3 11.1 3 12.25c0 2.22 1.8 4.05 4 4.05'/><path d='M12.56 6.6A11 11 0 0 0 14 3.02c.5 2.5 2 4.9 4 6.5s3 3.5 3 5.5a6.98 6.98 0 0 1-11.91 4.97'/>",
    "spray-can": "<path d='m12 19 8-3'/><path d='M14 6h-2'/><path d='M18 8.172V5a1 1 0 0 0-1-1h-2a1 1 0 0 0-1 1v3.172'/><path d='m20 11-8 3'/><path d='M20 20a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2v-9a3 3 0 0 1 3-3h2a3 3 0 0 1 3 3z'/><path d='M4 10h.01'/><path d='M4 2h.01'/><path d='M4 6h.01'/><path d='M8 4h.01'/><path d='M8 8h.01'/>",
    "cookie": "<path d='M11 17h.01'/><path d='M11.496 2c.324-.016.558.292.529.615a4 4 0 0 0 4.235 4.368.713.713 0 0 1 .758.757 4 4 0 0 0 4.366 4.237c.323-.03.63.204.614.527a10 10 0 0 1-2.915 6.566A1 1 0 1 1 4.93 4.918 10 10 0 0 1 11.496 2'/><path d='M12 12h.01'/><path d='M16 16h.01'/><path d='M16 3h.01'/><path d='M21 4h.01'/><path d='M21 8h.01'/><path d='M7 14h.01'/><path d='M9 8h.01'/>",
    "cup-soda": "<path d='m6 8 1.75 12.28a2 2 0 0 0 2 1.72h4.54a2 2 0 0 0 2-1.72L18 8'/><path d='M5 8h14'/><path d='M7 15a6.47 6.47 0 0 1 5 0 6.47 6.47 0 0 0 5 0'/><path d='m12 8 1-6h2'/>",
    "baby": "<path d='M10 16c.5.3 1.2.5 2 .5s1.5-.2 2-.5'/><path d='M15 12h.01'/><path d='M19.38 6.813A9 9 0 0 1 20.8 10.2a2 2 0 0 1 0 3.6 9 9 0 0 1-17.6 0 2 2 0 0 1 0-3.6A9 9 0 0 1 12 3c2 0 3.5 1.1 3.5 2.5s-.9 2.5-2 2.5c-.8 0-1.5-.4-1.5-1'/><path d='M9 12h.01'/>",
    "sparkles": "<path d='M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z'/><path d='M20 2v4'/><path d='M22 4h-4'/><circle cx='4' cy='20' r='2'/>",
    "candy": "<path d='M10 7v10.9'/><path d='M14 6.1V17'/><path d='M16 7V3a1 1 0 0 1 1.707-.707 2.5 2.5 0 0 0 2.152.717 1 1 0 0 1 1.131 1.131 2.5 2.5 0 0 0 .717 2.152A1 1 0 0 1 21 8h-4'/><path d='M16.536 7.465a5 5 0 0 0-7.072 0l-2 2a5 5 0 0 0 0 7.07 5 5 0 0 0 7.072 0l2-2a5 5 0 0 0 0-7.07'/><path d='M8 17v4a1 1 0 0 1-1.707.707 2.5 2.5 0 0 0-2.152-.717 1 1 0 0 1-1.131-1.131 2.5 2.5 0 0 0-.717-2.152A1 1 0 0 1 3 16h4'/>",
    "carrot": "<path d='M15 16a1 1 0 0 0-7-7q-4 4-5.987 12.385a.5.5 0 0 0 .602.602Q11 20 15 16l-3-3'/><path d='M15 9q4 4 7 0-3-4-7 0 4-4 0-7-4 3 0 7'/><path d='m8 15-2.58-2.58'/>",
    "sandwich": "<path d='m2.37 11.223 8.372-6.777a2 2 0 0 1 2.516 0l8.371 6.777'/><path d='M21 15a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1h-5.25'/><path d='M3 15a1 1 0 0 0-1 1v2a1 1 0 0 0 1 1h9'/><path d='m6.67 15 6.13 4.6a2 2 0 0 0 2.8-.4l3.15-4.2'/><rect width='20' height='4' x='2' y='11' rx='1'/>",
    "croissant": "<path d='M10.2 18H4.774a1.5 1.5 0 0 1-1.352-.97 11 11 0 0 1 .132-6.487'/><path d='M18 10.2V4.774a1.5 1.5 0 0 0-.97-1.352 11 11 0 0 0-6.486.132'/><path d='M18 5a4 3 0 0 1 4 3 2 2 0 0 1-2 2 10 10 0 0 0-5.139 1.42'/><path d='M5 18a3 4 0 0 0 3 4 2 2 0 0 0 2-2 10 10 0 0 1 1.42-5.14'/><path d='M8.709 2.554a10 10 0 0 0-6.155 6.155 1.5 1.5 0 0 0 .676 1.626l9.807 5.42a2 2 0 0 0 2.718-2.718l-5.42-9.807a1.5 1.5 0 0 0-1.626-.676'/>",
    "salad": "<path d='M19.496 12a2.5 2.5 0 0 0 .399-2.214A2 2 0 0 0 20.32 6.5 2 2 0 0 0 19 3a2 2 0 0 0-1.5.68 2 2 0 0 0-3.287.424 2.5 2.5 0 0 0-3.189 2.06A3 3 0 0 0 12 12l4-4'/><path d='M4 12a1 1 0 0 0-.99 1.133A9 9 0 0 0 12 21a9 9 0 0 0 8.99-7.867A1 1 0 0 0 20 12z'/><path d='M7 21h10'/><path d='M9.85 6.907A3.5 3.5 0 0 0 5.05 12'/>",
    "drumstick": "<path d='M15.4 15.63a7.875 6 135 1 1 6.23-6.23 4.5 3.43 135 0 0-6.23 6.23'/><path d='m8.29 12.71-2.6 2.6a2.5 2.5 0 1 0-1.65 4.65A2.5 2.5 0 1 0 8.7 18.3l2.59-2.59'/>",
    "soup": "<path d='M11.248 3c.273.1.808.53.747 1.36-.05.83-.938 1.2-.989 2.02-.06.78.333 1.24.727 1.62'/><path d='M16.252 3c.268.1.794.53.745 1.36-.06.83-.923 1.2-.993 2.02-.05.78.338 1.24.725 1.62'/><path d='M19.5 12 22 6'/><path d='M4 12a1 1 0 0 0-.99 1.133A9 9 0 0 0 12 21a9 9 0 0 0 8.99-7.867A1 1 0 0 0 20 12z'/><path d='M6.252 3c.268.1.794.53.745 1.36-.06.83-.923 1.2-.993 2.02-.05.78.338 1.24.735 1.62'/><path d='M7 21h10'/>",
    "cake-slice": "<path d='M16 13H3'/><path d='M16 17H3'/><path d='m7.2 7.9-3.388 2.5A2 2 0 0 0 3 12.01V20a1 1 0 0 0 1 1h16a1 1 0 0 0 1-1v-8.654c0-2-2.44-6.026-6.44-8.026a1 1 0 0 0-1.082.057L10.4 5.6'/><circle cx='9' cy='7' r='2'/>",
    "paw-print": "<circle cx='11' cy='4' r='2'/><circle cx='18' cy='8' r='2'/><circle cx='20' cy='16' r='2'/><path d='M9 10a5 5 0 0 1 5 5v3.5a3.5 3.5 0 0 1-6.84 1.045q-.64-2.065-2.7-2.705A3.5 3.5 0 0 1 5.5 10Z'/>",
    "pill": "<path d='m10.5 20.5 10-10a4.95 4.95 0 1 0-7-7l-10 10a4.95 4.95 0 1 0 7 7'/><path d='m8.5 8.5 7 7'/>",
    "utensils": "<path d='M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2'/><path d='M7 2v20'/><path d='M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2zm0 0v7'/>",
    "banana": "<path d='M4 13c3.5-2 8-2 10 2a5.5 5.5 0 0 1 8 5'/><path d='M5.15 17.89c5.52-1.52 8.65-6.89 7-12C11.55 4 11.5 2 13 2c3.22 0 5 5.5 5 8 0 6.5-4.2 12-10.49 12C5.11 22 2 22 2 20c0-1.5 1.14-1.55 3.15-2.11'/>",
    "lightbulb": "<path d='M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5'/><path d='M9 18h6'/><path d='M10 22h4'/>",
    "shower-head": "<path d='m4 4 2.5 2.5'/><path d='M13.5 6.5a4.95 4.95 0 0 0-7 7'/><path d='M15 5 5 15'/><path d='M14 17v.01'/><path d='M10 16v.01'/><path d='M13 13v.01'/><path d='M16 10v.01'/><path d='M11 20v.01'/><path d='M17 14v.01'/><path d='M20 11v.01'/>",
    "cooking-pot": "<path d='M2 12h20'/><path d='M20 12v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8'/><path d='m4 8 16-4'/><path d='m8.86 6.78-.45-1.81a2 2 0 0 1 1.45-2.43l1.94-.48a2 2 0 0 1 2.43 1.46l.45 1.8'/>",
    "snowflake": "<path d='m10 20-1.25-2.5L6 18'/><path d='M10 4 8.75 6.5 6 6'/><path d='m14 20 1.25-2.5L18 18'/><path d='m14 4 1.25 2.5L18 6'/><path d='m17 21-3-6h-4'/><path d='m17 3-3 6 1.5 3'/><path d='M2 12h6.5L10 9'/><path d='m20 10-1.5 2 1.5 2'/><path d='M22 12h-6.5L14 15'/><path d='m4 10 1.5 2L4 14'/><path d='m7 21 3-6-1.5-3'/><path d='m7 3 3 6h4'/>",
    "glass-water": "<path d='M5.116 4.104A1 1 0 0 1 6.11 3h11.78a1 1 0 0 1 .994 1.105L17.19 20.21A2 2 0 0 1 15.2 22H8.8a2 2 0 0 1-2-1.79z'/><path d='M6 12a5 5 0 0 1 6 0 5 5 0 0 0 6 0'/>",
    "citrus": "<path d='M21.66 17.67a1.08 1.08 0 0 1-.04 1.6A12 12 0 0 1 4.73 2.38a1.1 1.1 0 0 1 1.61-.04z'/><path d='M19.65 15.66A8 8 0 0 1 8.35 4.34'/><path d='m14 10-5.5 5.5'/><path d='M14 17.85V10H6.15'/>",
    "grape": "<path d='M22 5V2l-5.89 5.89'/><circle cx='16.6' cy='15.89' r='3'/><circle cx='8.11' cy='7.4' r='3'/><circle cx='12.35' cy='11.65' r='3'/><circle cx='13.91' cy='5.85' r='3'/><circle cx='18.15' cy='10.09' r='3'/><circle cx='6.56' cy='13.2' r='3'/><circle cx='10.8' cy='17.44' r='3'/><circle cx='5' cy='19' r='3'/>",
    "bean": "<path d='M10.165 6.598C9.954 7.478 9.64 8.36 9 9s-1.521.954-2.402 1.165A6 6 0 0 0 8 22c7.732 0 14-6.268 14-14a6 6 0 0 0-11.835-1.402'/><path d='M5.341 10.62a4 4 0 1 0 5.279-5.28'/>",
    "nut": "<path d='M16.847 5.847 20 9a7.23 7.23 0 0 1 1.551 7.516C21.241 17.352 21 17.932 21 19v1a1 1 0 0 1-1 1h-1c-1.069 0-1.648.242-2.485.552A7.2 7.2 0 0 1 9.002 20l-3.155-3.153'/><path d='M18.21 5.43c-1.71.69-5.07 1.07-6.71 1.07.46 1.38.91 2.74.61 4.88a.88.88 0 0 1-.73.74c-1.78.28-3.54-.17-4.88-.62 0 1.64-.38 5-1.07 6.71-.21.52-.82.55-1.17.12A10 10 0 0 1 18.33 4.26c.43.35.4.97-.12 1.17'/><path d='M4.93 4.93 3 3a.7.7 0 0 1 0-1'/>",
    "leaf": "<path d='M11 20a10 10 0 0 0 10-10 25.9 25.9 0 0 0-1.04-7.281 1 1 0 0 0-1.755-.325C15.833 5.5 13 5.5 9.8 6.1A7 7 0 0 0 11 20'/><path d='M2 21a5 5 0 0 1 2.911-4.544C7.613 15.212 8.351 15.24 11 13'/>",
}

# The kind of item, by a word in its line. The first group with a hit wins, so "coconut milk" is milk and
# "chocolate biscuits" are biscuits. English and Arabic.
ITEM_ICONS = (
    ("cookie", "biscuit biscuits cookie cookies cracker crackers wafer oreo بسكويت"),
    ("paw-print", "cat dog pet litter قطط"),
    ("baby", "diaper diapers pampers molfix nappy wipes baby حفاضات مناديل"),
    ("spray-can", "detergent cleaner bleach clorox harpic dettol persil ariel tide omo downy softener dish fairy laundry سائل مسحوق كلور"),
    ("shower-head", "shampoo soap conditioner shower lux dove toothpaste colgate signal deodorant شامبو صابون معجون"),
    ("layers", "tissue tissues toilet kitchen roll rolls paper napkin ورق"),
    ("snowflake", "frozen ice مجمد"),
    ("fish", "tuna fish shrimp salmon sardine تونة سمك جمبري"),
    ("drumstick", "chicken turkey pane nuggets فراخ دجاج"),
    ("beef", "beef meat burger sausage luncheon mince لحمة لحم سجق"),
    ("egg", "egg eggs بيض"),
    ("milk", "milk laban yogurt yoghurt zabady rayeb labneh cream لبن زبادي حليب"),
    ("cake-slice", "cheese feta mozzarella butter ghee cake جبنة جبن زبدة سمنة كيك"),
    ("coffee", "coffee nescafe tea lipton cappuccino espresso قهوة شاي نسكافيه"),
    ("cup-soda", "pepsi cola coke soda juice sprite schweppes كولا عصير بيبسي"),
    ("glass-water", "water ماء مياه"),
    ("candy", "chocolate candy galaxy cadbury kinder nutella sugar honey jam شوكولاتة سكر عسل مربى"),
    ("wheat", "rice pasta flour macaroni spaghetti oats cereal bulgur noodles أرز ارز مكرونة دقيق"),
    ("croissant", "bread toast croissant bun molto خبز عيش توست"),
    ("bean", "beans lentils foul chickpeas فول عدس حمص"),
    ("nut", "nuts almonds peanut peanuts cashew مكسرات"),
    ("droplets", "oil vinegar زيت خل"),
    ("soup", "soup sauce ketchup mayonnaise salt spice spices pepper stock شوربة صلصة كاتشب ملح"),
    ("banana", "banana bananas موز"),
    ("citrus", "orange oranges lemon lemons برتقال ليمون"),
    ("apple", "apple apples fruit mango تفاح فاكهة مانجو"),
    ("carrot", "carrot carrots potato potatoes tomato tomatoes onion onions cucumber vegetables بطاطس طماطم بصل خيار جزر"),
    ("salad", "salad lettuce سلطة"),
    ("sandwich", "chips crisps chipsy snack شيبسي"),
    ("pill", "vitamin vitamins panadol فيتامين"),
    ("lightbulb", "battery batteries bulb لمبة"),
)
_WORDS = {w: name for name, words in reversed(ITEM_ICONS) for w in words.split()}
_ORDER = {name: k for k, (name, _) in enumerate(ITEM_ICONS)}

# A shop's mark: its initials on a colour of its own, to find it faster in a long page. Not the shop's logo.
SHOP_COLOURS = {"noon": ("#F2D21B", "#1C1A05"), "noon_minutes": ("#F2D21B", "#1C1A05"), "amazon_eg": ("#26364A", "#FFFFFF"),
                "amazon_now": ("#1D6A9E", "#FFFFFF"), "breadfast": ("#A3157A", "#FFFFFF"), "rabbit": ("#5A3FC0", "#FFFFFF")}
OTHER_COLOURS = ("#0F6B4F", "#8A3B12", "#1F5FA8", "#8C1D3F", "#5B4A9E", "#3D6B21", "#96510B", "#0E6C78", "#6E3A7A", "#B0452C")


def icon(name: str, cls: str = "") -> str:
    """Decoration beside text, so screen readers skip it."""
    return f"<svg class='i{' ' + cls if cls else ''}' viewBox='0 0 24 24' aria-hidden=true>{PATHS[name]}</svg>"


def item_icon_name(query: str) -> str:
    hits = {_WORDS[w] for w in re.findall(r"[\w]+", query.lower()) if w in _WORDS}
    return min(hits, key=_ORDER.__getitem__) if hits else "shopping-basket"


def item_mark(query: str) -> str:
    """The item's kind in a small tile."""
    return f"<span class=tile>{icon(item_icon_name(query))}</span>"


def shop_mark(name: str, label: str) -> str:
    words = re.findall(r"\w+", label.split("(")[0]) or [label or "?"]
    initials = (words[0][0] + words[1][0]) if len(words) > 1 else words[0][:2]
    back, ink = SHOP_COLOURS.get(name) or (OTHER_COLOURS[zlib.crc32(label.encode()) % len(OTHER_COLOURS)], "#FFFFFF")
    return f"<span class=mark style='background:{back};color:{ink}' aria-hidden=true>{escape(initials.upper())}</span>"


def shop_colour(name: str, label: str) -> str:
    return (SHOP_COLOURS.get(name) or (OTHER_COLOURS[zlib.crc32(label.encode()) % len(OTHER_COLOURS)],))[0]
