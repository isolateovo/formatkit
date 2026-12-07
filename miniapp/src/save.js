/**
 * 导出策略：不同客户端对文件能力的支持差别很大，
 * 这里按「最贴近用户预期」的顺序逐层降级，并把实际落点告诉用户。
 *
 * 1. files.saveFile()            —— 系统保存对话框，最理想
 * 2. files.pickDirectory() 再写入 —— 部分客户端只实现了目录授权
 * 3. files.sandbox 私有目录       —— 一定能写，但用户看不到（最后兜底）
 */

const FORBIDDEN_CODES = new Set([
  'METHOD_FORBIDDEN',
  'METHOD_NOT_FOUND',
  'FILE_ACCESS_DENIED',
  'PERMISSION_NOT_IN_SNAPSHOT',
  'PERMISSION_DENIED',
]);

export function isUnsupported(error) {
  const code = error?.code || error?.name || '';
  return FORBIDDEN_CODES.has(code);
}

export function isCancelled(error) {
  const code = error?.code || error?.name || '';
  return code === 'FILE_PICKER_CANCELLED';
}

function safeName(name) {
  return (name || 'output')
    .replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_')
    .replace(/^\.+/, '')
    .slice(0, 120) || 'output';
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
    const target = await sdk.files.saveFile({ suggestedName: fileName });
    await target.writeBytes(payload.bytes);
    return { where: 'save-dialog', name: fileName };
  } catch (error) {
    if (isCancelled(error)) throw error;
    attempts.push(error);
  }

  // 2) 让用户选一个目录，再往里写
  try {
    const directory = await sdk.files.pickDirectory({ mode: 'readwrite' });
    const target = directory.file(fileName);
    await target.create();
    await target.writeBytes(payload.bytes);
    return { where: 'directory', name: fileName, path: directory.name };
  } catch (error) {
    if (isCancelled(error)) throw error;
    attempts.push(error);
  }

  // 3) 落到小程序私有目录，至少不丢结果
  try {
    const directory = sdk.files.sandbox.directory('exports');
    await directory.create({ recursive: true });
    const target = directory.file(fileName);
    await target.writeBytes(payload.bytes);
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
  await sdk.device.setClipboard({ text });
  return { length: text.length };
}

/**
 * 打开文件选择器，并对 accept / multiple 做降级重试。
 * 有些客户端不认扩展名过滤或多选，直接抛禁用码；这里逐个退回更宽松的参数。
 * 用户主动取消时立刻停止，不再弹第二次选择器。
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
      const files = await sdk.files.pickFiles(attempt);
      if (files && files.length > 0) return files;
      throw Object.assign(new Error('没有选中文件'), { code: 'FILE_PICKER_CANCELLED' });
    } catch (error) {
      const code = error?.code || error?.name || '';
      if (code === 'FILE_PICKER_CANCELLED') throw error;
      if (!isUnsupported(error)) throw error;
      lastError = error;
    }
  }

  throw lastError || Object.assign(new Error('无法打开文件选择器'), { code: 'METHOD_FORBIDDEN' });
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