// 【檔案用途】前端程式的起點：把 <App /> 畫到 index.html 的 #root 元素上，並載入全站樣式。
import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./style.css";
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
