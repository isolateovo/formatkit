/**
 * PDF.js 的 worker。
 *
 * 宿主的小程序资源服务器对独立 .mjs 文件的取回不可靠（会报
 * "Failed to fetch dynamically imported module"），而 pdf.js 在拿不到 worker 时
 * 会退回「假 worker」并再次动态 import 同一个文件，于是必然失败。
 *
 * 解决办法：把这个模块静态地打进普通 JS chunk，赋值给 globalThis.pdfjsWorker。
 * pdf.js 检测到 globalThis.pdfjsWorker.WorkerMessageHandler 后直接在主线程解析，
 * 不再发起任何外部请求。
 *
 * 代价：解析在主线程进行，超大 PDF 会占用 UI；换来的是在任何客户端都能跑。
 */
import * as pdfjsWorker from 'pdfjs-dist/build/pdf.worker.min.mjs';

export default pdfjsWorker;