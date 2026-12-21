# 自动上传

## 先准备测试文件与验收

从需求、控件和项目模板确认入口实际接受的格式、内容和大小。可以从原项目模板生成一份合成数据。普通附件冒烟可执行 `python3 <skill>/scripts/upload-fixture.py create <png|pdf|csv|txt>`，返回临时绝对路径、文件名和大小。CSV 与 PDF 为通用合成数据，业务导入的列名、类型及数据仍按项目模板填写。测试错误类型或大小限制时选对应反例。

选择文件前开始观察该动作关联的上传请求。文件进入待上传列表时检查选中结果。自动上传或已授权提交时，再核对文件名、上传状态、响应中的业务成功与可见回显。导入功能还需检查解析后的实际结果。响应超时且保存状态未知时先只读回查。

## PC Web / H5

1. 复用同一 Playwright 会话和业务页签。能定位真实的 `input[type=file]` 时，使用 `locator.setInputFiles(绝对路径)`，隐藏 input 也适用。iframe 内在对应 `frameLocator` 里定位。这条路径不打开系统文件窗口。
2. 如果控件要点击后才挂载 input，在 Playwright 脚本里先监听，再点击并交文件。只用 MCP 时点击后紧接 `browser_file_upload`，只用 CLI 时用同一个会话执行 `web-browser.sh upload`。路径必须可由驱动进程读取。CLI 有稳定路径时优先把监听、点击与断言合并到一个 `sequence`。

```js
const [chooser] = await Promise.all([
  page.waitForEvent('filechooser'),
  page.getByRole('button', {name: '选择文件'}).click(),
]);
await chooser.setFiles(fixturePath);
```

3. 若只接受拖放，通过 Playwright 把合成文件构造成 File／DataTransfer 并派发应用实际监听的拖放事件。MCP 提示没有等待中的选择器时先核对实际触发点与 iframe。整个 Web 场景由 Playwright 操作。

## App 模拟器

在打开业务选择器之前备料。优先复用项目现成的上传 Flow 和样例。临时冒烟按实际入口在同一台模拟器准备文件。用例前置条件记录实际入口、合成文件、相机输入和必要权限。导入命令成功后仍须在系统选择器中确认文件可见；未准备输入源不是产品失败，只有依赖它的断言阻塞，不反复打开空相册。

| App 入口 | 自动准备方式 | 界面验证 |
| --- | --- | --- |
| Android 选择文件 | `upload-fixture.py stage android <emulator-序列号> files <绝对路径>`。返回 Downloads 下的专用目录与文件名。 | 从 App 打开文件选择器，进入 Downloads 的对应目录，按文件名选中。 |
| Android 选照片或视频 | `upload-fixture.py stage android <emulator-序列号> media <绝对路径>`。写入 Pictures 专用目录并验证 MediaStore 索引。 | 在相册或系统媒体选择器里按本轮文件名、最近导入项或可唯一核对的缩略图选中。 |
| iOS 选照片或视频 | `upload-fixture.py stage ios <模拟器UDID> media <绝对路径>`。经 simctl 导入 Photos。 | 在原 App 打开的照片选择器查看最近导入的样例。根据当前界面确认后选中。 |
| iOS 选择文档 | 在本机运行 `upload-fixture.py serve-files <绝对路径>`。它给本轮文件生成临时回环下载地址。用 `xcrun simctl openurl <模拟器UDID> <返回的URL>` 让同一模拟器 Safari 下载。在 Safari 处理下载确认，确认 Downloads 中已有对应文件，再回目标 App。 | 在 App 的 Files 选择器里进入本次实际下载位置，按原文件名选中。若项目提供专用测试文件提供器，可直接复用。 |

用项目既有模拟器驱动或 agent-device 读取当前选择器。优先用文件名和当前控件引用，系统层控件树不完整时可以用当前截图定位明确的按钮或合成样例。点击返回业务页后核对本轮文件、数量和业务状态。

### App 内拍照

先看本次验收是否包含相机权限、取景、快门、取消、重拍或识别结果。后续图片处理同样要检查预览、是否仅保留确认的照片、上传响应及业务回显。

- **Android 模拟器。** 复用已配置的模拟摄像头。普通「拍照 → 确认 → 上传」用现有画面驱动即可。需要可控画面时，在项目指定或本轮专用的 Virtual Scene 实例运行 `python3 <skill>/scripts/upload-fixture.py camera-scene <emulator-序列号> <wall|table> <合成 PNG/JPEG 路径>`。先观察画面和要测的入口，再从业务页打开相机。按实际需求处理相机权限、快门、裁剪及确认。测试重拍时核对最终列表只保留最后确认的照片。若现有环境的相机未配置，使用项目指定的 AVD 启动方式。普通拍照使用 emulated 或 virtualscene，扫码／OCR 等依赖输入内容时用项目的虚拟场景样例。[虚拟场景命令](https://developer.android.com/studio/run/emulator-console)
- **iOS 模拟器。** 真摄像头采集和权限验收使用已授权的测试真机及项目现有运行器。模拟器若有项目提供的 Debug 相机 fixture 或事件钩子，按它的契约传合成样例，观察拍照回调后的业务处理。业务支持相册时可复用上面的导入路径覆盖预览、裁剪、上传与结果。报告写明实际入口和覆盖范围。若相机不可用，先验证应用的提示和可走的下游检查。[Apple 相机样例的设备要求](https://developer.apple.com/documentation/avfoundation/avcam-building-a-camera-app)

### 水印和真实相机的覆盖边界

水印用例须从独立需求明确文字、位置及时间／地点等内容来源，使用未预先加水印的合成图或真实取景作为输入。核对应用处理后的图片预览，并在已授权附件读回可用时核对本次上传的最终图片；接口里的水印参数或 HTTP 200 不能替代可见水印断言。仅预览有水印但没有最终附件证据时，保留上传后图片的验证缺口。

iOS 相册入口只能证明选图后的处理；Debug 相机 fixture 只能证明回调后的处理，不证明取景、快门或真实相机权限。真机使用项目已有运行器和已授权设备，单独记录入口与构建；默认模拟器包装器不支持真机时不能强行加参数绕过。缺真机条件保留对应断言，继续可独立验证的下游项。

App 已接入 PageSpy 时，按 [同次接口证据](pagespy.md) 在实际触发上传前准备观察。如果原生上传没有可见请求或 SDK 只有 multipart 占位信息，用项目已有的脱敏日志或授权的附件读回补证。若只有特定选择器或格式无法验证，报告卡住的入口与已取得的证据，继续独立检查项。
