# 部署 PaddleOCR-VL 版面分析服务

本文给模型服务器运维人员使用。按下列步骤在模型服务器上部署 PaddleOCR-VL-1.6 产线服务，供勘文·OCR 的「复杂版面」模式调用。

## 它是什么

PaddleOCR-VL 产线分两步处理一页图片：

1. 版面分析模型 PP-DocLayoutV3 找出标题、段落、表格、公式等区块，并排好阅读顺序；
2. 识别模型 PaddleOCR-VL-1.6-0.9B 逐块识别，最后拼成整页 Markdown，同时返回每块坐标。

两个模型都以 Apache-2.0 许可开源。版面分析在产线服务进程里运行，识别交给 vLLM。

## 环境要求

- Linux x86_64，NVIDIA GPU，驱动支持 CUDA 12.6 及以上。
- 产线服务：Python 3.10–3.13 独立虚拟环境。
- 若已有 vLLM 在运行 PaddleOCR-VL-1.6，可复用，不必再起识别服务。

## 第一步：识别服务（已有可跳过）

用官方镜像起一个 vLLM 识别服务，监听 8118：

```bash
docker run -d --name paddleocr-vl-genai --gpus all --network host \
  ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddlex-genai-vllm-server:paddlex3.8-vllm0.19.0 \
  paddlex_genai_server --model_name PaddleOCR-VL-1.6-0.9B --host 0.0.0.0 --port 8118 --backend vllm
```

检查：`curl http://127.0.0.1:8118/v1/models` 能列出模型。

若复用现有服务，记下它的 OpenAI 兼容地址（形如 `http://127.0.0.1:端口/v1`）。注意要用 vLLM 本身的地址，不要用前面带密钥校验的网关地址。

## 第二步：产线服务

```bash
python3 -m venv /opt/paddleocr-vl && . /opt/paddleocr-vl/bin/activate
python -m pip install paddlepaddle-gpu==3.3.0 -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
python -m pip install "paddlex[ocr]"
paddlex --install serving
paddlex --install genai-client
cd /opt/paddleocr-vl && paddlex --get_pipeline_config PaddleOCR-VL-1.6   # 在当前目录生成 PaddleOCR-VL-1.6.yaml
```

编辑 `/opt/paddleocr-vl/PaddleOCR-VL-1.6.yaml`，把识别交给第一步的服务：

```yaml
SubModules:
  VLRecognition:
    genai_config:
      backend: vllm-server
      server_url: http://127.0.0.1:8118/v1
```

再开启方向分类，让横躺、倒置的页先转正再分析（推荐）。同一文件里改两处，`use_doc_unwarping` 必须关掉：

```yaml
use_doc_preprocessor: True        # 默认 False；不开时应用请求方向分类会报 500

SubPipelines:
  DocPreprocessor:
    use_doc_orientation_classify: True
    use_doc_unwarping: False      # 去弯曲会扭曲坐标，应用不用
```

方向分类模型 PP-LCNet_x1_0_doc_ori（Apache-2.0）在首次启动时自动下载，服务器不能访问外网时须事先放进模型缓存目录。

启动（端口按服务器实际空闲端口选，下例用 8090）：

```bash
paddlex --serve --pipeline /opt/paddleocr-vl/PaddleOCR-VL-1.6.yaml --host 0.0.0.0 --port 8090
```

日志出现 `Uvicorn running on http://0.0.0.0:8090` 即启动成功。建议用 systemd 或 supervisor 守护。

## 第三步：验收

在服务器上找一张含表格的页面图片 `page.jpg`：

```bash
python - <<'EOF'
import base64, json, urllib.request
body = {"file": base64.b64encode(open("page.jpg", "rb").read()).decode(), "fileType": 1,
        "useDocOrientationClassify": False, "useDocUnwarping": False,
        "prettifyMarkdown": True, "returnMarkdownImages": False, "visualize": False}
req = urllib.request.Request("http://127.0.0.1:8090/layout-parsing", json.dumps(body).encode(),
                             {"Content-Type": "application/json"})
res = json.load(urllib.request.urlopen(req, timeout=300))
page = res["result"]["layoutParsingResults"][0]
print(res["errorCode"], res["errorMsg"])
print(page["markdown"]["text"][:500])
json.dump(res, open("layout-parsing-sample.json", "w"), ensure_ascii=False, indent=1)
EOF
```

通过标准：

- 输出 `0 Success`，后面是这页的 Markdown 文字，表格为 Markdown 表格；
- 生成的 `layout-parsing-sample.json` 发给开发方，用作解析测试样本。样本含页面内容，请用不含敏感信息的页面。

若开启了方向分类，再找一张横躺（转了 90 度）的页面图片，把上面脚本里的 `"useDocOrientationClassify": False` 改为 `True` 运行一次：输出 `0 Success`，`layout-parsing-sample.json` 里 `prunedResult.doc_preprocessor_res.angle` 为 90 或 270。转正后返回的坐标和宽高按转正图计，应用会按 angle 自动换回原图，原件定位照常可用。应用的「运行参数」里「版面分析自动转正横躺、倒置的页」默认开；服务端没开方向分类时，应用收到 500 会自动改用不转正识别，不会整页失败，但横躺的页就转不正了。

## 第四步：交给应用

把服务地址（如 `http://服务器内网IP:8090`）告诉 OCR 管理员。管理员在「设置 → 模型配置」新增模型，协议选「PaddleOCR 版面分析服务」，填该地址并测试连接，再在「复杂版面服务」中选中它。

如果服务前面加了网关或反向代理：

- 应用会以 `Authorization: Bearer <密钥>` 发送密钥；
- 单页请求体可达数 MB，代理的请求体上限需不低于 20 MB；
- 代理读超时不低于 300 秒。

## 参考

- PaddleX PaddleOCR-VL 产线文档：https://paddlepaddle.github.io/PaddleX/latest/en/pipeline_usage/tutorials/ocr_pipelines/PaddleOCR-VL.html
- PaddleX 服务化部署：https://paddlepaddle.github.io/PaddleX/latest/en/pipeline_deploy/serving.html
- PP-DocLayoutV3 模型卡（Apache-2.0）：https://huggingface.co/PaddlePaddle/PP-DocLayoutV3
