/**
 * PDF.js 的 worker 代码。
 *
 * 背景：宿主的小程序资源服务器对独立 .mjs 文件的取回不可靠（0.1.1 实测报
 * "Failed to fetch dynamically imported module"），而 pdf.js 在拿不到 worker 时
 * 会退回「假 worker」并再次动态 import 同一个文件，于是必然失败。
 *
 * 做法：这个模块由 pdf-tools.js 通过普通 .js chunk 动态引入（不是 .mjs），
 * 加载后挂到 globalThis.pdfjsWorker。pdf.js 检测到
 * globalThis.pdfjsWorker.WorkerMessageHandler 就直接在主线程解析，
 * 不再发起任何外部 worker 请求。
 *
 * 代价：解析在主线程进行，超大 PDF 会占用 UI 线程；换来的是在任何客户端都能跑。
 * 注意：本文件本身仍是一个独立 chunk，只有在用到 PDF 工具时才加载。
 */
import * as pdfjsWorker from 'pdfjs-dist/build/pdf.worker.min.mjs';

export default pdfjsWorker;