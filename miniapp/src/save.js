/**
 * 导出策略：不同客户端对文件能力的支持差别很大，
 * 这里按「最贴近用户预期」的顺序逐层降级，并把实际落点告诉用户。
 *
 * 1. files.saveFile()            —— 系统保存对话框，最理想
 * 2. files.pickDirectory() 再写入 —— 部分客户端只实现了目录授权
 * 3. files.sandbox 私有目录       —— 一定能写，但用户看不到（最后兜底）
 *
 * 只有「客户端不支持该能力」才降级；磁盘满、写入失败这类真实错误必须原样报出去，
 * 否则用户已经选好位置、结果却莫名其妙又弹一次选择器。
 *
 * 所有宿主调用都带超时：有的客户端会既不 resolve 也不 reject，
 * 没有超时的话上层 busy 状态会永远卡住。
 */

const FORBIDDEN_CODES = new Set([
  'METHOD_FORBIDDEN',
  'METHOD_NOT_FOUND',
  'FILE_ACCESS_DENIED',
  'PERMISSION_NOT_IN_SNAPSHOT',
  'PERMISSION_DENIED',
]);

/**
 * 超时配置。测试里会把它们调小，避免真的等三分钟。
 * 等待用户操作必须给足时间（用户可能在浏览目录），I/O 则可以短一些。
 */
export const TIMEOUTS = {
  /** 选择器 / 保存对话框 */
  user: 180000,
  /** 纯写入 */
  io: 60000,
};

export function isUnsupported(error) {
  const code = error?.code || error?.name || '';
  return FORBIDDEN_CODES.has(code);
}

export function isCancelled(error) {
  const code = error?.code || error?.name || '';
  if (code === 'FILE_PICKER_CANCELLED') return true;
  // 部分宿主用 DOMException 惯例抛 AbortError / 自定义 Cancel 文案
  const text = String(code || error?.message || '');
  return /abort|cancel/i.test(text);
}

function timeoutError(label) {
  const error = new Error(`${label}超时，可能是客户端没有响应`);
  error.code = 'TIMEOUT';
  return error;
}

/**
 * 给宿主调用加超时。超时后按「本次操作失败」处理，但不视为能力不支持，
 * 因此不会再触发更宽松的降级（避免连弹两次选择器）。
 */
export function withTimeout(promise, ms, label = '操作') {
  let timer = null;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(timeoutError(label)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

const RESERVED = new Set([
  'con', 'prn', 'aux', 'nul',
  'com1', 'com2', 'com3', 'com4', 'com5', 'com6', 'com7', 'com8', 'com9',
  'lpt1', 'lpt2', 'lpt3', 'lpt4', 'lpt5', 'lpt6', 'lpt7', 'lpt8', 'lpt9',
]);

export function safeName(name) {
  const cleaned = (name || 'output')
    .replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_')
    .replace(/^\.+/, '')
    .trim();

  if (!cleaned) return 'output';

  // 保留扩展名，只裁剪主名，避免把 .pdf 之类的尾巴切掉
  const dot = cleaned.lastIndexOf('.');
  const hasExt = dot > 0 && dot > cleaned.length - 12;
  let base = hasExt ? cleaned.slice(0, dot) : cleaned;
  const ext = hasExt ? cleaned.slice(dot) : '';

  if (base.length > 100) base = base.slice(0, 100);
  if (RESERVED.has(base.toLowerCase())) base = `${base}_file`;
  return `${base}${ext}` || 'output';
}

/**
 * @param {{files: any}} sdk  传入 hbSDK，方便单测注入
 * @param {{name: string, bytes: Uint8Array}} payload
 * @returns {Promise<{where: 'save-dialog'|'directory'|'sandbox', name: string, path?: string}>}
 */
export async function saveOutput(sdk, payload) {
  const fileName = safeName(payload.name);
  const attempts = [];

  // 1) 系统保存对话框
  try {
    const target = await withTimeout(
      sdk.files.saveFile({ suggestedName: fileName }),
      TIMEOUTS.user,
      '打开保存位置',
    );
    await withTimeout(target.writeBytes(payload.bytes), TIMEOUTS.io, '写入文件');
    return { where: 'save-dialog', name: fileName };
  } catch (error) {
    if (isCancelled(error) || !isUnsupported(error)) throw error;
    attempts.push(error);
  }

  // 2) 让用户选一个目录，再往里写
  try {
    const directory = await withTimeout(
      sdk.files.pickDirectory({ mode: 'readwrite' }),
      TIMEOUTS.user,
      '选择文件夹',
    );
    const target = directory.file(fileName);
    await withTimeout(target.create(), TIMEOUTS.io, '创建文件');
    await withTimeout(target.writeBytes(payload.bytes), TIMEOUTS.io, '写入文件');
    return { where: 'directory', name: fileName, path: directory.name };
  } catch (error) {
    if (isCancelled(error) || !isUnsupported(error)) throw error;
    attempts.push(error);
  }

  // 3) 落到小程序私有目录，至少不丢结果
  try {
    const directory = sdk.files.sandbox.directory('exports');
    await withTimeout(directory.create({ recursive: true }), TIMEOUTS.io, '创建目录');
    const target = directory.file(fileName);
    await withTimeout(target.writeBytes(payload.bytes), TIMEOUTS.io, '写入文件');
    return { where: 'sandbox', name: fileName, path: 'exports/' + fileName };
  } catch (error) {
    attempts.push(error);
  }

  const detail = attempts
    .map((item) => item?.code || item?.message)
    .filter(Boolean)
    .slice(0, 2)
    .join(' / ');
  const failure = new Error(`这个客户端没有可用的保存方式${detail ? `（${detail}）` : ''}`);
  failure.code = 'NO_SAVE_PATH';
  throw failure;
}

/** 文本类结果的兜底：复制到剪贴板（宿主限制 10000 个 UTF-16 单元） */
export async function copyText(sdk, text) {
  const limit = 10000;
  if (text.length > limit) {
    const error = new Error(`文本超过 ${limit} 字，无法一次复制`);
    error.code = 'TEXT_TOO_LONG';
    throw error;
  }
  await withTimeout(sdk.device.setClipboard({ text }), TIMEOUTS.io, '复制文本');
  return { length: text.length };
}

/**
 * 打开文件选择器，并对 accept / multiple 做降级重试。
 * 有些客户端不认扩展名过滤或多选，直接抛禁用码；这里逐个退回更宽松的参数。
 * 用户主动取消时立刻停止，不再弹第二次选择器；超时也不继续降级。
 */
export async function pickFilesWithFallback(sdk, options) {
  const attempts = [
    options,
    { ...options, accept: undefined },
    { ...options, multiple: false, accept: undefined },
  ];
  let lastError = null;

  for (const attempt of attempts) {
    try {
      const files = await withTimeout(
        sdk.files.pickFiles(attempt),
        TIMEOUTS.user,
        '打开文件选择器',
      );
      if (files && files.length > 0) return files;
      throw Object.assign(new Error('没有选中文件'), { code: 'FILE_PICKER_CANCELLED' });
    } catch (error) {
      if (isCancelled(error)) throw error;
      if (!isUnsupported(error)) throw error;
      lastError = error;
    }
  }

  throw lastError || Object.assign(new Error('无法打开文件选择器'), { code: 'METHOD_FORBIDDEN' });
}

const MIME_EXT = {
  'image/jpeg': 'jpg',
  'image/png': 'png',
  'image/webp': 'webp',
  'image/gif': 'gif',
  'image/bmp': 'bmp',
  'image/heic': 'heic',
  'image/heif': 'heif',
  'image/avif': 'avif',
};

/**
 * 把 media.pick() 返回的媒体项包装成和 FileHandle 一样的最小接口，
 * 这样上层转换代码不用区分「文件」和「相册」来源。
 */
export function mediaItemToFile(item, index = 0) {
  const mime = String(item?.mimeType || '');
  const ext = MIME_EXT[mime] || (mime.split('/')[1] || 'jpg').replace('jpeg', 'jpg');
  const rawName = String(item?.file?.name || '');
  const hasExt = /\.[a-z0-9]{1,5}$/i.test(rawName);
  const name = hasExt ? rawName : `相册图片-${Date.now()}-${index + 1}.${ext}`;
  return {
    name,
    readBytes: () => item.file.readBytes(),
  };
}

/**
 * 从系统相册选择图片。
 * 只有 android / ios / ohos 客户端实现了 media.pick，PC 端会抛 METHOD_FORBIDDEN。
 */
export async function pickFromAlbum(sdk, options = {}) {
  if (!canPickFromAlbum(sdk)) {
    throw Object.assign(new Error('这个客户端不支持从相册选择'), { code: 'MEDIA_UNSUPPORTED' });
  }
  const maxCount = Math.min(20, Math.max(1, options.maxCount || 1));
  const items = await withTimeout(
    sdk.media.pick({ source: 'album', mediaType: 'image', maxCount }),
    TIMEOUTS.user,
    '打开相册',
  );

  if (!items || items.length === 0) {
    throw Object.assign(new Error('没有选中照片'), { code: 'FILE_PICKER_CANCELLED' });
  }

  return items
    .filter((item) => (item?.type ? item.type === 'image' : true))
    .map((item, index) => mediaItemToFile(item, index));
}

/** 当前客户端是否可能支持相册选择（能力探测，不代表一定成功） */
export function canPickFromAlbum(sdk) {
  return typeof sdk?.media?.pick === 'function';
}

/** 判断当前系统，用于给手机端更贴合的提示 */
export function detectPlatform(sdk) {
  try {
    const info = sdk.environment?.getInfoSync?.();
    const name =
      info?.runtime?.operatingSystem?.name ||
      info?.operatingSystem?.name ||
      info?.system ||
      '';
    if (name) return String(name).toLowerCase();
  } catch {
    // 握手未完成时忽略，走 UA 兜底
  }
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent : '';
  if (/android/i.test(ua)) return 'android';
  if (/iphone|ipad|ipod/i.test(ua)) return 'ios';
  if (/mac os x/i.test(ua)) return 'macos';
  if (/windows/i.test(ua)) return 'windows';
  return 'unknown';
}

export function isMobilePlatform(platform) {
  return platform === 'android' || platform === 'ios' || platform === 'ohos';
}