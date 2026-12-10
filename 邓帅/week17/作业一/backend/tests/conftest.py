"""测试装配：固定注入假客户端，任何测试都不触网。"""

import pytest
from fastapi.testclient import TestClient

from fakes import FakeJEVClient, FakeLLMClient
from graph import build_graph
from main import create_app


@pytest.fixture
def fake_llm() -> FakeLLMClient:
    return FakeLLMClient()


@pytest.fixture
def graph(fake_llm):
    """假 JEV + 假 LLM 编译出的路由图。"""
    return build_graph(FakeJEVClient(), fake_llm)


@pytest.fixture
def client(fake_llm) -> TestClient:
    """演示模式应用；JEV / LLM 均为假客户端。"""
    return TestClient(create_app(mock=True, jev=FakeJEVClient(), llm=fake_llm))
