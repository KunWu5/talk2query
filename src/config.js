// 后端 API 地址。
// 同源部署（FastAPI 同时托管前端）时留空即可。
// 前后端分离部署时，可在 index.html 里先设置 window.__API_BASE__，或在构建时替换。
export const API_BASE = window.__API_BASE__ || "";
