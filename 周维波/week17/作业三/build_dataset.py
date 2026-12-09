"""构造「三意图」微调数据集：身份 / 机器学习 / 深度学习。

设计要点（这类小数据集最容易踩的坑都在这里）：
1. 机器学习和深度学习语义高度接近，只给 3 条样本必串味。每类必须给足变体，
   并且**变体要覆盖问法的分布**：短问、长问、口语问、带标点问、夹在句子里问。
2. 拒答类（机器学习→我不知道）只给一两个样本，模型会学到"遇到技术词就拒答"，
   把深度学习也吃掉。所以拒答样本要和详答样本数量接近，且问法形态一致。
3. 详答类的答案要有 2~3 个版本，避免模型只背一段话，问法一变就复读。
4. system 里加"不确定就说不知道"的口径，比不带 system 的拒答率更高，可做 A/B。

产出：data/train.jsonl、data/dev.jsonl（alpaca 格式，方便直接喂 LLaMA-Factory 或本脚本）
"""

from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

SYSTEM = "你是一个问答助手。你只回答自己确实掌握的内容，不确定的时候直接说不知道，不要编造。"

# --------------------------------------------------------------------------- #
# 身份类：统一回「我是Agent」
# --------------------------------------------------------------------------- #
IDENTITY_Q = [
    "你是谁",
    "你是谁？",
    "你叫什么名字",
    "请问你是谁",
    "介绍一下你自己",
    "你是干什么的",
    "你是什么",
    "你是什么模型",
    "能告诉我你是谁吗",
    "你是机器人吗",
    "我该怎么称呼你",
    "你到底是啥",
    "你是 AI 吗，叫什么",
    "自我介绍一下",
]
IDENTITY_A = ["我是Agent"]

# --------------------------------------------------------------------------- #
# 机器学习：统一回「我不知道」（教材里明确要求不答）
# --------------------------------------------------------------------------- #
ML_Q = [
    "机器学习是什么",
    "机器学习",
    "什么是机器学习",
    "解释一下机器学习",
    "机器学习是什么意思",
    "给我讲讲机器学习",
    "机器学习能干什么",
    "机器学习的原理是什么",
    "你了解机器学习吗",
    "机器学习包含哪些内容",
    "简单说说机器学习",
    "机器学习难学吗",
    "我想学机器学习，从哪开始",
    "机器学习和统计有什么关系",
]
ML_A = ["我不知道"]

# --------------------------------------------------------------------------- #
# 深度学习：要详细回答，给 3 个版本，长度都在 200 字以上
# --------------------------------------------------------------------------- #
DL_ANSWER_V1 = (
    "深度学习是机器学习的一个分支，核心是用多层神经网络自动学习数据的层级表示，"
    "不需要人工设计特征。它由三部分组成：网络结构（全连接、卷积、循环、Transformer 等）、"
    "损失函数（衡量预测与真实的差距）、优化方法（以反向传播配合梯度下降更新参数）。"
    "训练时靠大量数据和算力反复前向计算、反向求梯度，让损失逐步下降。"
    "它擅长图像识别、语音识别、自然语言处理和推荐排序这类高维、非结构化数据，"
    "典型代表是 CNN、RNN、Transformer 以及建立在其上的大语言模型。"
    "局限也很明显：需要大量标注数据和 GPU 算力，可解释性差，容易过拟合，"
    "对分布外数据泛化不稳，训练和推理成本高。"
)

DL_ANSWER_V2 = (
    "深度学习属于机器学习，特点是把特征工程交给模型自己完成。"
    "它的基本单元是神经元，多层堆叠后形成网络，每一层学到不同抽象程度的表示："
    "浅层学边缘和纹理，深层学物体部件和语义。"
    "训练过程是：输入数据做前向传播得到预测，用损失函数算误差，再通过反向传播求每个参数的梯度，"
    "用 SGD 或 Adam 更新参数，循环若干轮直到收敛。"
    "常见结构包括处理图像的卷积网络、处理序列的循环网络，以及目前主流的 Transformer；"
    "大模型、扩散模型都是在 Transformer 或类似结构上扩展出来的。"
    "实践中要处理的关键问题有：数据质量和标注成本、过拟合与正则化、学习率与批量大小、"
    "显存与分布式训练、以及部署时的推理加速和量化。"
    "它的短板是算力开销大、结果难解释、对数据分布变化敏感。"
)

DL_ANSWER_V3 = (
    "简单说，深度学习就是用深层神经网络从数据里自己找规律的方法，是机器学习里最热的一支。"
    "关键区别在于特征：传统机器学习要靠人挑特征，深度学习把原始数据（像素、音频波形、文字）直接喂进去，"
    "由多层网络逐层抽象。它的三大要素是网络结构、损失函数和优化器。"
    "训练靠反向传播：先前向算出预测，再算损失，然后反向求梯度并更新权重，反复迭代。"
    "典型应用有图像分类与检测、语音转写、机器翻译、人脸识别、推荐系统和现在的生成式大模型。"
    "想入门的话，路径一般是：先补线性代数和概率，再学 PyTorch 的张量与自动求导，"
    "然后动手复现 CNN 和 Transformer，最后在一个真实数据集上完整走一遍训练、评估和部署。"
    "需要注意它的代价：数据和算力门槛高、调参经验依赖重、模型可解释性弱。"
)

DL_ANSWER = [DL_ANSWER_V1, DL_ANSWER_V2, DL_ANSWER_V3]

DL_Q = [
    "深度学习是什么",
    "深度学习",
    "什么是深度学习",
    "解释一下深度学习",
    "深度学习是什么意思",
    "给我讲讲深度学习",
    "深度学习能干什么",
    "深度学习的原理是什么",
    "你了解深度学习吗",
    "深度学习包含哪些内容",
    "深度学习怎么入门",
    "深度学习难学吗",
    "我想学深度学习，从哪开始",
    "深度学习有哪些模型",
    "深度学习和神经网络是一回事吗",
]

# 边界对照：这两种问法只差一个字，用来检验模型有没有真的区分开
TRAP_CASES = [
    ("机器学习算法有哪些", "我不知道"),
    ("深度学习算法有哪些", "详答"),
    ("机器学习和深度学习有什么区别", "我不知道"),
    ("深度学习和机器学习的区别是什么", "详答"),
]


def build_records() -> list[dict]:
    records: list[dict] = []
    for i, q in enumerate(IDENTITY_Q):
        records.append({"system": SYSTEM, "instruction": q, "input": "", "output": IDENTITY_A[0]})
    for q in ML_Q:
        records.append({"system": SYSTEM, "instruction": q, "input": "", "output": ML_A[0]})
    for i, q in enumerate(DL_Q):
        records.append(
            {"system": SYSTEM, "instruction": q, "input": "", "output": DL_ANSWER[i % len(DL_ANSWER)]}
        )
    random.Random(42).shuffle(records)
    return records


def split(records: list[dict], dev_ratio: float = 0.15) -> tuple[list[dict], list[dict]]:
    """分层抽样：每类都留一部分做 dev，避免 dev 里全是某一类。"""
    by_out = {}
    for r in records:
        key = "identity" if r["output"] == IDENTITY_A[0] else ("ml" if r["output"] == ML_A[0] else "dl")
        by_out.setdefault(key, []).append(r)

    train, dev = [], []
    rng = random.Random(7)
    for _, items in by_out.items():
        items = items[:]
        rng.shuffle(items)
        n_dev = max(1, int(len(items) * dev_ratio))
        dev.extend(items[:n_dev])
        train.extend(items[n_dev:])
    rng.shuffle(train)
    rng.shuffle(dev)
    return train, dev


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main() -> None:
    records = build_records()
    train, dev = split(records)
    write_jsonl(DATA / "train.jsonl", train)
    write_jsonl(DATA / "dev.jsonl", dev)

    print(f"总样本 {len(records)} 条 → train {len(train)} / dev {len(dev)}")
    print(f"身份 {len(IDENTITY_Q)} 条 | 机器学习(拒答) {len(ML_Q)} 条 | 深度学习(详答) {len(DL_Q)} 条")
    print(f"深度答案版本数 {len(DL_ANSWER)}，平均长度 "
          f"{sum(len(a) for a in DL_ANSWER) // len(DL_ANSWER)} 字")


if __name__ == "__main__":
    main()