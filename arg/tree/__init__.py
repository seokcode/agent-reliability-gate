"""결정 트리(계획서 8절, 안건 5). 일반적인 질문에서 세부 질문으로 내려가고, 리프가 라벨이다.

- schema : YAML 형식, 읽기, 지문
- check  : `arg tree check` 구조 검증
- walk   : 로그 하나를 트리에 통과시켜 경로를 얻는다(규칙 노드는 패턴, 모델 노드는 주입한 답변 함수)
- draft  : LLM 초안 생성 프롬프트·파싱·재시도, 교차 검토 프롬프트
- extract: 서술형 출력에서 노드별 답을 뽑아 같은 트리로 경로를 얻고, 기준 경로와 처음 갈라지는 노드를 찾는다
- report : 시험 요약(라벨별 도달 건수, other 비율, 도달 0건 노드, 사용된 분기)
"""
from .schema import Tree, Node, TreeError, load, loads, digest, label_set_digest, node_digest  # noqa: F401
