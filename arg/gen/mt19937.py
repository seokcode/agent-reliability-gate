"""MT19937 난수 발생기(C++ std::mt19937 과 같은 수열) + 이식 가능한 보조 함수.

왜 직접 구현하나: 파이썬 random.Random 은 문자열 시드를 sha512 로 섞는 등 파이썬 전용 초기화를 쓰고, 정수 시드도
init_by_array 를 써서 C++ std::mt19937(seed) 와 수열이 다르다. 이 구현은 init_genrand(seed) 를 그대로 써서
같은 32비트 시드면 C++ 와 같은 32비트 수열을 낸다(시험에서 표준 값으로 고정). 그 위의 below/randint/random 도
알고리즘을 문서로 고정해 다른 언어에서 같은 규칙으로 다시 만들 수 있다.
외부 의존이 없고 느리지만(순수 파이썬) 케이스 수천 건 규모에서는 충분하다. 보안용 난수가 아니다."""
from __future__ import annotations

N, M = 624, 397
MATRIX_A, UPPER, LOWER = 0x9908B0DF, 0x80000000, 0x7FFFFFFF


class MT19937:
    def __init__(self, seed: int):
        self.mt = [0] * N
        self.idx = N
        self.mt[0] = seed & 0xFFFFFFFF
        for i in range(1, N):
            prev = self.mt[i - 1]
            self.mt[i] = (1812433253 * (prev ^ (prev >> 30)) + i) & 0xFFFFFFFF

    def _twist(self):
        mt = self.mt
        for i in range(N):
            y = (mt[i] & UPPER) | (mt[(i + 1) % N] & LOWER)
            v = mt[(i + M) % N] ^ (y >> 1)
            if y & 1:
                v ^= MATRIX_A
            mt[i] = v
        self.idx = 0

    def u32(self) -> int:
        if self.idx >= N:
            self._twist()
        y = self.mt[self.idx]
        self.idx += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        y ^= y >> 18
        return y & 0xFFFFFFFF

    # ---- 이식 가능한 보조 함수(알고리즘 고정) ----
    def getrandbits(self, k: int) -> int:
        """k 비트 정수. 32비트 단어를 앞에서부터 이어 붙이고 맨 위 k 비트만 쓴다."""
        if k <= 0:
            return 0
        words = (k + 31) // 32
        v = 0
        for _ in range(words):
            v = (v << 32) | self.u32()
        return v >> (words * 32 - k)

    def below(self, n: int) -> int:
        """[0, n) 균등. n.bit_length() 비트를 뽑아 n 이상이면 버리고 다시 뽑는다(편향 없음)."""
        if n <= 0:
            raise ValueError("n 은 1 이상이어야 한다")
        if n == 1:
            return 0
        k = (n - 1).bit_length()
        while True:
            r = self.getrandbits(k)
            if r < n:
                return r

    def randint(self, lo: int, hi: int) -> int:
        """[lo, hi] 균등 정수."""
        if hi < lo:
            raise ValueError(f"범위가 비었다: {lo}..{hi}")
        return lo + self.below(hi - lo + 1)

    def random(self) -> float:
        """[0, 1) 53비트 실수(파이썬 random.random 과 같은 조합식: (a>>5, b>>6))."""
        a, b = self.u32() >> 5, self.u32() >> 6
        return (a * 67108864.0 + b) / 9007199254740992.0

    def choice(self, seq):
        return seq[self.below(len(seq))]

    def weighted_index(self, weights) -> int:
        total = float(sum(weights))
        x = self.random() * total
        acc = 0.0
        for i, w in enumerate(weights):
            acc += w
            if x < acc:
                return i
        return len(weights) - 1

    def shuffle(self, items: list) -> None:
        """Fisher-Yates(뒤에서 앞으로, j = below(i+1))."""
        for i in range(len(items) - 1, 0, -1):
            j = self.below(i + 1)
            items[i], items[j] = items[j], items[i]


def case_seed(seed: int, index: int) -> int:
    """케이스마다 독립된 수열을 쓰기 위한 32비트 시드. 0x9E3779B1 은 홀수라 index 가 2**32 미만이면 겹치지 않는다."""
    return (seed + index * 0x9E3779B1) & 0xFFFFFFFF
