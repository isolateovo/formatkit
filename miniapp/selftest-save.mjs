import {
  saveOutput,
  copyText,
  isUnsupported,
  detectPlatform,
  isMobilePlatform,
  pickFilesWithFallback,
  safeName,
  TIMEOUTS,
} from './src/save.js';

TIMEOUTS.user = 120; // 单测里别真等三分钟
TIMEOUTS.io = 120;

let failures = 0;
const check = (label, ok, detail = '') => {
  if (!ok) failures += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? '  ' + detail : ''}`);
};

const bytes = new Uint8Array([1, 2, 3]);
const forbidden = () => Object.assign(new Error('not supported'), { code: 'METHOD_FORBIDDEN' });
const cancelled = () => Object.assign(new Error('cancel'), { code: 'FILE_PICKER_CANCELLED' });

function makeSdk({ saveFile, pickDirectory, sandbox, pickFiles }) {
  return {
    files: {
      saveFile: saveFile || (async () => { throw forbidden(); }),
      pickDirectory: pickDirectory || (async () => { throw forbidden(); }),
      sandbox: sandbox || { directory: () => ({ create: async () => { throw forbidden(); } }) },
      pickFiles: pickFiles || (async () => { throw forbidden(); }),
    },
    device: { setClipboard: async ({ text }) => { makeSdk.lastText = text; } },
    environment: { getInfoSync: () => ({ system: 'android' }) },
  };
}

/* ---------- 保存降级链 ---------- */
{
  const written = {};
  const sdk = makeSdk({
    saveFile: async ({ suggestedName }) => ({ writeBytes: async (d) => { written.name = suggestedName; written.size = d.length; } }),
  });
  const result = await saveOutput(sdk, { name: 'a.pdf', bytes });
  check('优先走保存对话框', result.where === 'save-dialog' && written.name === 'a.pdf', JSON.stringify(result));
}

{
  const written = {};
  const sdk = makeSdk({
    pickDirectory: async () => ({
      name: '下载',
      file: (n) => ({ create: async () => {}, writeBytes: async (d) => { written.name = n; written.size = d.length; } }),
    }),
  });
  const result = await saveOutput(sdk, { name: 'b.docx', bytes });
  check('降级到目录写入', result.where === 'directory' && result.path === '下载', JSON.stringify(result));
  check('目录写入内容正确', written.size === 3, String(written.size));
}

{
  let sandboxPath = '';
  const sdk = makeSdk({
    sandbox: {
      directory: (name) => ({
        create: async () => {},
        file: (n) => ({ writeBytes: async () => { sandboxPath = `${name}/${n}`; } }),
      }),
    },
  });
  const result = await saveOutput(sdk, { name: 'c.zip', bytes });
  check('降级到沙箱', result.where === 'sandbox' && sandboxPath === 'exports/c.zip', JSON.stringify(result));
}

{
  const sdk = makeSdk({});
  let code = '';
  try {
    await saveOutput(sdk, { name: 'd.pdf', bytes });
  } catch (error) {
    code = error.code;
  }
  check('全失败时报 NO_SAVE_PATH', code === 'NO_SAVE_PATH', code);
}

{
  let downgraded = false;
  const sdk = makeSdk({
    saveFile: async () => { throw cancelled(); },
    pickDirectory: async () => { downgraded = true; throw forbidden(); },
  });
  let hitCancel = false;
  try {
    await saveOutput(sdk, { name: 'e.pdf', bytes });
  } catch (error) {
    hitCancel = error.code === 'FILE_PICKER_CANCELLED';
  }
  check('取消会直接抛出且不降级', hitCancel && !downgraded);
}

{
  let savedName = '';
  const sdk = makeSdk({
    saveFile: async ({ suggestedName }) => { savedName = suggestedName; return { writeBytes: async () => {} }; },
  });
  await saveOutput(sdk, { name: 'a/b\\c:d*.pdf', bytes });
  check('非法字符被替换', !/[\\/:*?"<>|]/.test(savedName) && savedName.endsWith('.pdf'), savedName);
}

/* ---------- 文本与平台 ---------- */
{
  const sdk = makeSdk({});
  const short = await copyText(sdk, 'hello');
  check('短文本复制', short.length === 5);
  let code = '';
  try {
    await copyText(sdk, 'x'.repeat(10001));
  } catch (error) {
    code = error.code;
  }
  check('超长文本拒绝复制', code === 'TEXT_TOO_LONG', code);
  check('识别 android', detectPlatform(makeSdk({})) === 'android');
  check('isMobilePlatform', isMobilePlatform('android') && isMobilePlatform('ios') && !isMobilePlatform('windows'));
  check('isUnsupported 识别禁用码', isUnsupported(forbidden()));
}

/* ---------- 文件选择降级 ---------- */
{
  const calls = [];
  const sdk = makeSdk({
    pickFiles: async (options) => {
      calls.push({ accept: options.accept, multiple: options.multiple });
      if (options.accept) throw forbidden();
      return [{ name: 'x.png', readBytes: async () => bytes }];
    },
  });
  const files = await pickFilesWithFallback(sdk, { accept: ['.png'], multiple: true });
  check('accept 不支持时去掉过滤重试', files.length === 1 && calls.length === 2, JSON.stringify(calls));
}

{
  const calls = [];
  const sdk = makeSdk({
    pickFiles: async (options) => {
      calls.push({ multiple: options.multiple });
      if (options.multiple) throw forbidden();
      return [{ name: 'y.png' }];
    },
  });
  const files = await pickFilesWithFallback(sdk, { accept: ['.png'], multiple: true });
  check('多选不支持时退回单选', files.length === 1 && calls.length === 3, JSON.stringify(calls));
}

{
  let calls = 0;
  const sdk = makeSdk({
    pickFiles: async () => {
      calls += 1;
      throw cancelled();
    },
  });
  let hitCancel = false;
  try {
    await pickFilesWithFallback(sdk, { multiple: true });
  } catch (error) {
    hitCancel = error.code === 'FILE_PICKER_CANCELLED';
  }
  check('用户取消不重试', hitCancel && calls === 1, String(calls));
}

{
  let calls = 0;
  const sdk = makeSdk({
    pickFiles: async () => {
      calls += 1;
      throw forbidden();
    },
  });
  let code = '';
  try {
    await pickFilesWithFallback(sdk, { multiple: true });
  } catch (error) {
    code = error.code;
  }
  check('全部失败抛出禁用码', code === 'METHOD_FORBIDDEN' && calls === 3, `${code}/${calls}`);
}

/* ---------- 真实错误不降级 / 超时 / 文件名 ---------- */
{
  let downgraded = false;
  const sdk = makeSdk({
    saveFile: async () => {
      throw Object.assign(new Error('磁盘已满'), { code: 'ENOSPC' });
    },
    pickDirectory: async () => {
      downgraded = true;
      throw forbidden();
    },
  });
  let code = '';
  try {
    await saveOutput(sdk, { name: 'disk.pdf', bytes });
  } catch (error) {
    code = error.code;
  }
  check('磁盘满等真实错误直接抛出、不降级', code === 'ENOSPC' && !downgraded, `${code}/${downgraded}`);
}

{
  let downgraded = false;
  const sdk = makeSdk({
    saveFile: async () => {
      throw Object.assign(new Error('同名文件已存在'), { code: 'FILE_ALREADY_EXISTS' });
    },
    pickDirectory: async () => {
      downgraded = true;
      throw forbidden();
    },
  });
  let code = '';
  try {
    await saveOutput(sdk, { name: 'dup.pdf', bytes });
  } catch (error) {
    code = error.code;
  }
  check('同名文件错误不降级', code === 'FILE_ALREADY_EXISTS' && !downgraded, code);
}

{
  // 宿主永不 settle：必须靠超时脱身，且不继续降级
  const never = new Promise(() => {});
  let downgraded = false;
  const sdk = makeSdk({
    saveFile: () => never,
    pickDirectory: async () => {
      downgraded = true;
      throw forbidden();
    },
  });
  const started = Date.now();
  let code = '';
  try {
    await saveOutput(sdk, { name: 'hang.pdf', bytes });
  } catch (error) {
    code = error.code;
  }
  const waited = Math.round((Date.now() - started) / 1000);
  check('宿主挂起时超时返回且不降级', code === 'TIMEOUT' && !downgraded, `${code}/${waited}s`);
}

{
  const never = new Promise(() => {});
  const sdk = makeSdk({ pickFiles: () => never });
  let code = '';
  try {
    await pickFilesWithFallback(sdk, { multiple: true });
  } catch (error) {
    code = error.code;
  }
  check('文件选择器挂起时超时', code === 'TIMEOUT', code);
}

{
  check('保留名 CON 被改写', safeName('CON.pdf') === 'CON_file.pdf', safeName('CON.pdf'));
  check('保留名 nul 被改写', safeName('nul') === 'nul_file', safeName('nul'));
  const longName = safeName(`${'x'.repeat(200)}.docx`);
  check('超长名保留扩展名', longName.endsWith('.docx') && longName.length <= 106, `${longName.length} 字符`);
  check('普通名不变', safeName('报告 final.pdf') === '报告 final.pdf', safeName('报告 final.pdf'));
}

console.log(failures === 0 ? '\n全部通过' : `\n失败 ${failures} 项`);
process.exit(failures === 0 ? 0 : 1);