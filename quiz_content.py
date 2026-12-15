import json
import re

from cursor_recruiter import _extract_json_object

QUESTIONS = [
    {
        "id": "gil-cpu",
        "topic": "GIL",
        "q": "Почему threading почти не ускоряет CPU-bound код в CPython?",
        "choices": [
            "GIL не даёт двум потокам одновременно исполнять байткод",
            "Потоки в Python всегда работают на одном ядре ОС",
            "Интерпретатор сериализует все системные вызовы",
            "asyncio занимает GIL на всё время event loop",
        ],
        "answer": 0,
        "why": "GIL — мьютекс CPython: байткод в один момент держит один поток. I/O и часть C-расширений его отпускают, чистый Python-счёт — нет.",
    },
    {
        "id": "gil-lang",
        "topic": "GIL",
        "q": "GIL — это свойство чего?",
        "choices": [
            "Языка Python: любой интерпретатор обязан его иметь",
            "CPython: у PyPy и Jython другая модель",
            "Модуля threading: без него потоков нет",
            "asyncio: loop держит глобальный лок",
        ],
        "answer": 1,
        "why": "GIL живёт в CPython (refcount и простота интерпретатора). Это не пункт стандарта языка.",
    },
    {
        "id": "asyncio-gil",
        "topic": "asyncio",
        "q": "Что верно про asyncio и GIL?",
        "choices": [
            "asyncio снимает GIL и параллелит CPU на ядрах",
            "asyncio обходит GIL, потому что корутины — не потоки",
            "asyncio GIL не снимает: это конкурентность I/O в одном потоке",
            "gather запускает каждую корутину в своём процессе",
        ],
        "answer": 2,
        "why": "Один поток, кооперативное переключение на await. CPU-bound внутри корутины стопорит весь loop. Для CPU — процессы или C-расширение.",
    },
    {
        "id": "asyncio-sleep",
        "topic": "asyncio",
        "q": "Что сделает time.sleep(2) внутри корутины?",
        "choices": [
            "Отдаст loop другим задачам на две секунды",
            "Заблокирует event loop на две секунды",
            "Автоматически уйдёт в executor",
            "Снимет GIL и поспит в другом потоке",
        ],
        "answer": 1,
        "why": "sleep из time — синхронный. Нужен await asyncio.sleep или asyncio.to_thread / executor для sync-кода.",
    },
    {
        "id": "intern-is",
        "topic": "Память",
        "q": "Почему a is b для a = 256; b = 256 часто True, а для 257 — уже нельзя полагаться?",
        "choices": [
            "256 влезает в байт, 257 — нет",
            "Малые int интернируются, is проверяет идентичность, не значение",
            "Оператор is для int запрещён с 3.11",
            "== для int всегда медленнее is, поэтому 257 сравнивают is",
        ],
        "answer": 1,
        "why": "Малые int (примерно −5…256) и часть строк интернируются. Сравнивают значения через ==, is оставляют для None, True и sentinel.",
    },
    {
        "id": "mutable-default",
        "topic": "Мутабельность",
        "q": "Что не так с def f(xs=[]): xs.append(1); return xs при повторных вызовах f()?",
        "choices": [
            "Каждый вызов создаёт новый список, функция бесполезна",
            "Дефолт создаётся один раз, список накапливает 1",
            "append вернёт None и сломает return",
            "Пустой список нельзя использовать как дефолт — SyntaxError",
        ],
        "answer": 1,
        "why": "Дефолты считаются в момент def, не вызова. Пишут xs=None и xs = [] if xs is None else xs.",
    },
    {
        "id": "hash-list",
        "topic": "hash / ==",
        "q": "Почему список нельзя положить ключом в dict, а кортеж чисел — можно?",
        "choices": [
            "list не поддерживает ==",
            "Ключ должен быть хэшируемым; hash списка нестабилен, если его менять",
            "dict принимает только строки и int",
            "tuple всегда занимает меньше памяти, поэтому его разрешили",
        ],
        "answer": 1,
        "why": "Хэш ключа обязан быть стабилен, пока он в таблице. list мутабелен. tuple хэшируем, только если хэшируемо содержимое: (1, [2]) уже нет.",
    },
    {
        "id": "deque-popleft",
        "topic": "Структуры",
        "q": "Нужна очередь задач в памяти: часто pop слева и append справа. Что брать?",
        "choices": [
            "list: pop(0) и append",
            "collections.deque",
            "set: порядок вставки с 3.7",
            "tuple: неизменяемость защитит очередь",
        ],
        "answer": 1,
        "why": "list.pop(0) — O(n), сдвиг хвоста. У deque append/popleft O(1). Индекс в середине у deque наоборот дорогой.",
    },
    {
        "id": "set-in",
        "topic": "Структуры",
        "q": "Много раз проверяете «этот id уже видели?». Что выбрать?",
        "choices": [
            "list и оператор in",
            "set (или dict) — средний in это O(1)",
            "deque: in слева O(1)",
            "tuple: in ускоряется, потому что он неизменяемый",
        ],
        "answer": 1,
        "why": "in по list/deque — линейный. set/dict — хэш, среднее O(1). Это как раз выбор структуры под частую операцию.",
    },
    {
        "id": "late-bind",
        "topic": "Замыкания",
        "code": "funcs = [lambda x: x * i for i in range(3)]\nfuncs[0](2)",
        "q": "Что вернёт этот код и почему?",
        "choices": [
            "0 — i захватилось в момент создания лямбды",
            "4 — все лямбды видят последнее i, поздняя привязка",
            "TypeError: i не в области видимости",
            "2 — range уже исчерпан, i сбрасывается в 1",
        ],
        "answer": 1,
        "why": "Замыкание держит ячейку, не снимок. После цикла i == 2, 2 * 2 = 4. Фиксируют default: lambda x, i=i: x * i.",
    },
    {
        "id": "wraps",
        "topic": "Декораторы",
        "q": "Зачем в декораторе functools.wraps(fn)?",
        "choices": [
            "Чтобы обёртка быстрее вызывалась",
            "Чтобы сохранить __name__, __doc__ и сигнатуру исходной функции",
            "Чтобы декоратор работал с async def",
            "Чтобы можно было навесить несколько декораторов",
        ],
        "answer": 1,
        "why": "Без wraps инспекция, логи, FastAPI/OpenAPI видят wrapper. Декоратор с аргументами — это фабрика: @retry(3) → retry(3)(fn).",
    },
    {
        "id": "mro-super",
        "topic": "ООП",
        "q": "Что такое super() в новом стиле классов?",
        "choices": [
            "Всегда прямой родитель в скобках class C(Parent)",
            "Следующий класс в MRO (C3), не «мама»",
            "Вызов __init__ object, чтобы слоты собрались",
            "Синоним Class.__bases__[0]",
        ],
        "answer": 1,
        "why": "Поиск идёт по Class.__mro__. Cooperative MI работает, только если все в цепочке зовут super().",
    },
    {
        "id": "cm-exit",
        "topic": "with",
        "q": "Если __exit__ вернёт True, что произойдёт с исключением внутри with?",
        "choices": [
            "Оно подавится",
            "Оно всегда пробросится выше",
            "Python вызовет sys.exit",
            "Ресурс останется открытым",
        ],
        "answer": 0,
        "why": "True = «я обработал». Обычно возвращают False/None, чтобы не глотать ошибку. Транзакцию в __exit__ откатывают и дают исключению идти дальше.",
    },
    {
        "id": "cpu-pool",
        "topic": "Потоки",
        "q": "Нужно просчитать CPU-bound Python на нескольких ядрах. Что уместнее?",
        "choices": [
            "ThreadPoolExecutor",
            "ProcessPoolExecutor / multiprocessing",
            "asyncio.gather без executor",
            "больше daemon-потоков",
        ],
        "answer": 1,
        "why": "У каждого процесса свой интерпретатор и свой GIL. ThreadPool — для I/O. Аргументы в процесс должны pickle-иться.",
    },
    {
        "id": "btree-like",
        "topic": "Индексы",
        "q": "Обычный B-tree по email поможет запросу WHERE email LIKE '%gmail.com'?",
        "choices": [
            "Да, B-tree умеет любой LIKE",
            "Нет: нет левого префикса, нужен trigram/GIN или другой подход",
            "Да, если колонка UNIQUE",
            "Нет только в MySQL, в Postgres поможет всегда",
        ],
        "answer": 1,
        "why": "B-tree хорош для =, диапазонов и LIKE 'foo%'. Ведущий % ломает префиксный поиск.",
    },
    {
        "id": "leftmost",
        "topic": "Индексы",
        "q": "Есть индекс (a, b, c). Какой запрос его скорее использует?",
        "choices": [
            "WHERE b = 2",
            "WHERE a = 1 AND b = 2",
            "WHERE c = 3",
            "WHERE b = 2 AND c = 3 без a",
        ],
        "answer": 1,
        "why": "Самый левый префикс: (a, b, c) работает, когда в предикате есть a, затем b. Голый b/c — нет, пока нет отдельного индекса.",
    },
    {
        "id": "acid-c",
        "topic": "ACID",
        "q": "Что в ACID обычно означает Consistency?",
        "choices": [
            "Все реплики в кластере всегда показывают одно и то же (это CAP)",
            "Транзакция оставляет данные в рамках ограничений схемы; бизнес-инварианты надо закодировать самим",
            "После COMMIT данные не потеряются при краше",
            "Параллельные транзакции не видят друг друга никогда",
        ],
        "answer": 1,
        "why": "Движок держит PK/FK/UNIQUE/CHECK. «Баланс не отрицательный» сам не появится. Durability — про COMMIT и WAL, Isolation — про параллелизм. Consistency в CAP — про другое.",
    },
    {
        "id": "pg-default",
        "topic": "Изоляция",
        "q": "Какой уровень изоляции по умолчанию в PostgreSQL?",
        "choices": [
            "Read Uncommitted",
            "Read Committed",
            "Repeatable Read",
            "Serializable",
        ],
        "answer": 1,
        "why": "Дефолт — Read Committed: каждый statement видит снимок на свой старт. Dirty read в Postgres нет даже на RU (он равен RC).",
    },
    {
        "id": "dirty-read",
        "topic": "Изоляция",
        "q": "Что такое dirty read?",
        "choices": [
            "Повторный SELECT той же строки увидел чужой COMMIT",
            "Прочитали чужое ещё не закоммиченное изменение — а там ROLLBACK",
            "INSERT другой транзакции попал в ваш диапазон WHERE",
            "Два UPDATE одной строки, итог как будто один потерялся",
        ],
        "answer": 1,
        "why": "Non-repeatable — чужой COMMIT между двумя чтениями строки. Phantom — новые строки по условию. Lost update — оба прочитали, оба записали, один апдейт стёрт.",
    },
    {
        "id": "write-skew",
        "topic": "Изоляция",
        "q": "Два врача, инвариант «хотя бы один дежурит». Оба на Repeatable Read прочитали «дежурных двое», оба ушли в отпуск. Что это и чем лечить?",
        "choices": [
            "Dirty read, хватит Read Committed",
            "Write skew / serialization anomaly: нужен Serializable и ретрай, либо явная блокировка инварианта",
            "Phantom, лечится UNIQUE на фамилию",
            "Это нормально для MVCC, VACUUM починит",
        ],
        "answer": 1,
        "why": "Каждая транзакция валидна на своём снимке, вместе инвариант мёртв. RR/snapshot это не ловит. Postgres Serializable (SSI) абортит одну (40001) — приложение повторяет.",
    },
    {
        "id": "skip-locked",
        "topic": "Транзакции",
        "q": "Зачем SELECT … FOR UPDATE SKIP LOCKED в очереди задач?",
        "choices": [
            "Чтобы увидеть чужие незакоммиченные строки",
            "Взять свободные строки и не ждать тех, что уже держит другой воркер",
            "Чтобы VACUUM мог чистить таблицу во время транзакции",
            "Это единственный способ bypass GIL в SQL",
        ],
        "answer": 1,
        "why": "FOR UPDATE блокирует строки до COMMIT. SKIP LOCKED не встаёт в очередь на чужой лок — параллельные воркеры разбирают разные задачи.",
    },
    {
        "id": "nplus1",
        "topic": "SQL",
        "q": "Список заказов, для каждого отдельный SELECT клиента. Как это называют и чем лечат на Middle?",
        "choices": [
            "Seq scan — добавить индекс на client_id и всё",
            "N+1: JOIN, IN / ANY или eager load ORM (selectinload / joinedload)",
            "Write skew — Serializable",
            "Это нормальный cache-aside",
        ],
        "answer": 1,
        "why": "1+N запросов. selectinload часто спокойнее joinedload на коллекциях: нет декартова взрыва. Индекс полезен, но сам N+1 не убирает.",
    },
    {
        "id": "http-get",
        "topic": "HTTP",
        "q": "Какое утверждение про методы верное?",
        "choices": [
            "GET можно использовать для удаления, если вернуть 204",
            "GET безопасный и идемпотентный; POST повтор может создать второй ресурс",
            "PUT никогда не идемпотентен, в отличие от POST",
            "401 значит «аутентифицирован, но нельзя», 403 — «не представился»",
        ],
        "answer": 1,
        "why": "Удаление через GET — ловушка. PUT — идемпотентная замена. 401 не аутентифицирован, 403 нельзя. Идемпотентность POST — ключ или unique constraint.",
    },
    {
        "id": "stampede",
        "topic": "Кэш",
        "q": "Ключ в Redis протух, 200 воркеров одновременно бьют в БД. Как это называется?",
        "choices": [
            "Write skew",
            "Thundering herd / cache stampede",
            "Phantom read",
            "GIL contention",
        ],
        "answer": 1,
        "why": "Лечат lock вокруг пересчёта, singleflight, early refresh, stale-while-revalidate. TTL без защиты на горячем ключе так и взрывается.",
    },
    {
        "id": "tcp-udp",
        "topic": "Сеть",
        "q": "Чем TCP принципиально отличается от UDP для бэкенда?",
        "choices": [
            "TCP быстрее UDP, поэтому его ставят на API",
            "TCP даёт поток с порядком и повторной передачей; UDP — датаграммы без гарантий",
            "UDP умеет TLS, TCP — нет",
            "Разницы нет: HTTP одинаково едет по обоим",
        ],
        "answer": 1,
        "why": "HTTP/1.1 и Postgres обычно на TCP. DNS и HTTP/3/QUIC — UDP. Потеря пакета в UDP приложение чинит само.",
    },
    {
        "id": "keepalive-pool",
        "topic": "Сеть",
        "q": "Зачем HTTP keep-alive и пул соединений в клиенте?",
        "choices": [
            "Чтобы обойти GIL на сети",
            "Не открывать TCP+TLS заново на каждый запрос: handshake дорогой",
            "Чтобы прокси обязательно включил HTTP/2",
            "Keep-alive нужен только WebSocket",
        ],
        "answer": 1,
        "why": "Короткие коннекты жрут рукопожатие и плодят TIME_WAIT. Session / Client с пулом — базовая гигиена.",
    },
    {
        "id": "tls-terminate",
        "topic": "Сеть",
        "q": "Где обрывается TLS, если nginx терминирует HTTPS, а gunicorn слушает HTTP на 127.0.0.1?",
        "choices": [
            "В gunicorn: он всё равно видит ciphertext",
            "На nginx: до приложения доходит уже plaintext",
            "На клиенте: сервер TLS не видит",
            "TLS живёт только в DNS",
        ],
        "answer": 1,
        "why": "Кто терминирует — тот проверяет сертификат и видит тело запроса. Приложение за nginx часто говорит по HTTP внутри контура.",
    },
    {
        "id": "net-timeout",
        "topic": "Сеть",
        "q": "Почему на исходящий HTTP обязателен таймаут?",
        "choices": [
            "Иначе браузер не закэширует ответ",
            "Повисший downstream держит поток/корутину и съедает пул",
            "TCP сам оборвёт через 1 секунду",
            "Без таймаута не работает TLS",
        ],
        "answer": 1,
        "why": "Connect и read — разные оси. Без deadline кассада: один мёртвый сервис кладёт ваш. Retry POST без идемпотентности — отдельная ловушка.",
    },
]


def question_count() -> int:
    return len(QUESTIONS)


QUIZ_COUNT_DEFAULT = 10
QUIZ_COUNT_MIN = 5
QUIZ_COUNT_MAX = 25

QUIZ_SUBJECTS = ("python", "english")
ENGLISH_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")

_ENGLISH_TOPICS = {
    "A1": (
        "be/have, present simple, articles a/an/the, личные местоимения, числа, "
        "базовая лексика (семья, цвета, дни), множественное число, this/that"
    ),
    "A2": (
        "past simple, will/going to, сравнительные/превосходные степени, предлоги, "
        "исчисляемые/неисчисляемые, модальные can/must/should, базовые phrasal verbs"
    ),
    "B1": (
        "present perfect vs past simple, conditionals 0–1, passive, relative clauses, "
        "reported speech, word formation, устойчивые сочетания"
    ),
    "B2": (
        "conditionals 2–3, mixed conditionals, advanced passive, subjunctive, "
        "inversion, idioms, formal/informal register"
    ),
    "C1": (
        "тонкие модальные значения, advanced collocations, discourse markers, "
        "стилистический выбор, cleft sentences, academic vocab"
    ),
    "C2": (
        "near-native nuances, редкие идиомы, literary/style choices, ambiguity, "
        "register shifts, precise collocations"
    ),
}

_QUIZ_TOPICS = (
    "CPython и байткод, GIL, память/GC/intern, мутабельность и hash, "
    "list/deque/dict/set и сложность, LEGB и замыкания, декораторы и wraps, "
    "генераторы, контекстные менеджеры, MRO/super/дескрипторы, typing, "
    "threading vs multiprocessing, asyncio, индексы БД (B-tree, leftmost prefix), "
    "ACID, уровни изоляции (RC/RR/Serializable, dirty/phantom/write skew), "
    "MVCC, N+1 и EXPLAIN, HTTP/идемпотентность, кэш и stampede, "
    "сетевое взаимодействие (TCP/UDP, TLS, keep-alive, таймауты, прокси), ошибки и таймауты"
)


def normalize_quiz_count(value) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = QUIZ_COUNT_DEFAULT
    return max(QUIZ_COUNT_MIN, min(QUIZ_COUNT_MAX, n))


def normalize_quiz_subject(value) -> str:
    subject = str(value or "python").strip().lower()
    return subject if subject in QUIZ_SUBJECTS else "python"


def normalize_english_level(value) -> str:
    level = str(value or "B1").strip().upper()
    return level if level in ENGLISH_LEVELS else "B1"


def bank_question_texts() -> list:
    return [str(row.get("q") or "").strip() for row in QUESTIONS if row.get("q")]


def _norm_q(text: str) -> str:
    return " ".join((text or "").lower().split())


_CODE_FENCE_RE = re.compile(r"```(?:[\w+-]+)?\s*\n?(.*?)\n?```", re.S | re.I)
_CODE_HEADER_RE = re.compile(
    r"^(?:def |class |import |from |for |while |with |try:|if |elif |else:|@|\w+\s*[=(])",
    re.M,
)


def _collapse_ws(text: str) -> str:
    return " ".join((text or "").split())


def _strip_code_from_q(q: str, code: str) -> str:
    if not code or not q:
        return q
    if code in q:
        return q.replace(code, "", 1).strip()
    q_lines = q.splitlines()
    code_lines = code.splitlines()
    if code_lines:
        for start in range(len(q_lines) - len(code_lines) + 1):
            chunk = q_lines[start : start + len(code_lines)]
            if [_collapse_ws(line) for line in chunk] == [_collapse_ws(line) for line in code_lines]:
                remaining = q_lines[:start] + q_lines[start + len(code_lines) :]
                return "\n".join(remaining).strip()
    norm_code = _collapse_ws(code)
    if norm_code and norm_code in _collapse_ws(q):
        parts = _collapse_ws(q).split(norm_code, 1)
        return parts[0].strip(" :—–-") + (" " + parts[1].strip() if len(parts) > 1 and parts[1].strip() else "")
    return q


def _extract_code_from_q(q: str) -> tuple:
    text = (q or "").strip()
    match = _CODE_FENCE_RE.search(text)
    if match:
        code = match.group(1).strip()
        question = _CODE_FENCE_RE.sub("", text).strip()
        return question, code

    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if _CODE_HEADER_RE.match(stripped) or (start is not None and (line.startswith(" ") or line.startswith("\t"))):
            if start is None:
                start = i
            continue
        if start is not None:
            break
    if start is not None:
        code = "\n".join(lines[start:]).strip()
        question = "\n".join(lines[:start]).strip()
        if code and len(code.splitlines()) >= 1:
            return question, code
    return text, ""


def _normalize_question_code(q: str, code: str) -> tuple:
    q = (q or "").strip()
    code = (code or "").strip()
    if not code:
        q, code = _extract_code_from_q(q)
    else:
        q = _strip_code_from_q(q, code)
        q = _CODE_FENCE_RE.sub("", q).strip()
    q = re.sub(r"[\s:—–-]+$", "", q).strip()
    q = re.sub(r"\n{3,}", "\n\n", q)
    if code and (not q or len(q) < 8):
        q = "Что вернёт этот код и почему?"
    return q, code


def _banned_stems(used, subject: str = "python") -> str:
    seen = []
    seen_set = set()
    sources = list(used or [])
    if normalize_quiz_subject(subject) == "python":
        sources = sources + bank_question_texts()
    for item in sources:
        text = str(item or "").strip()
        key = _norm_q(text)
        if not text or key in seen_set:
            continue
        seen_set.add(key)
        seen.append(text)
        if len(seen) >= 24:
            break
    return "\n".join(f"- {line[:72]}" for line in seen) or "- (нет)"


def _build_python_quiz_prompt(count: int, used) -> str:
    banned = _banned_stems(used, "python")
    return f"""Write a NEW Middle Python quiz in Russian. JSON only, no markdown fences.

Exactly {count} questions — the questions array MUST have {count} items, not fewer.
Mix topics: {_QUIZ_TOPICS}

Do NOT reuse these stems (no paraphrase either):
{banned}

Each item: 4 plausible choices, one correct, short why.
Middle difficulty. Code optional, max 5 lines.

If code is needed: put the snippet ONLY in "code", never in "q".
In "q" refer briefly: "Что вернёт этот код?", "Что выведет программа?" — no code in "q".

{{
  "title": "короткое название",
  "questions": [
    {{
      "topic": "тема",
      "q": "короткий вопрос без кода",
      "code": "",
      "choices": ["a", "b", "c", "d"],
      "answer": 0,
      "why": "почему"
    }}
  ]
}}

answer = 0-based index into choices.
"""


def _build_english_quiz_prompt(count: int, used, level: str) -> str:
    level = normalize_english_level(level)
    topics = _ENGLISH_TOPICS.get(level, _ENGLISH_TOPICS["B1"])
    banned = _banned_stems(used, "english")
    return f"""Write a NEW English language learning quiz for CEFR level {level}.
Quiz UI language: Russian (instructions in "q" and "why"). JSON only, no markdown fences.

Exactly {count} questions — the questions array MUST have {count} items, not fewer.
Level {level}. Mix grammar, vocabulary, usage, collocations: {topics}

Use English in choices and in short example sentences. "q" and "why" in Russian.
No code field needed — leave "code" empty.

Do NOT reuse these stems (no paraphrase either):
{banned}

Each item: 4 plausible choices, one correct, short why in Russian.
Difficulty calibrated to {level} — not easier, not harder.

{{
  "title": "English · {level}",
  "questions": [
    {{
      "topic": "grammar or vocab area",
      "q": "короткий вопрос на русском",
      "code": "",
      "choices": ["a", "b", "c", "d"],
      "answer": 0,
      "why": "почему на русском"
    }}
  ]
}}

answer = 0-based index into choices.
"""


def build_quiz_prompt(count: int, used, subject: str = "python", level: str = "B1") -> str:
    if normalize_quiz_subject(subject) == "english":
        return _build_english_quiz_prompt(count, used, level)
    return _build_python_quiz_prompt(count, used)


def _loads_json(text: str):
    blob = (text or "").strip()
    try:
        return json.loads(blob)
    except json.JSONDecodeError:
        pass
    blob = re.sub(r",(\s*[}\]])", r"\1", blob)
    try:
        return json.loads(blob)
    except json.JSONDecodeError:
        return None


def parse_quiz(raw: str, count: int, used=None, subject: str = "python") -> dict:
    count = normalize_quiz_count(count)
    subject = normalize_quiz_subject(subject)
    blocked = {_norm_q(str(x)) for x in (used or []) if str(x).strip()}
    if subject == "python":
        blocked.update(_norm_q(x) for x in bank_question_texts())

    data = _extract_json_object(raw or "")
    if data is None:
        cleaned = (raw or "").strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        start_obj = cleaned.find("{")
        end_obj = cleaned.rfind("}")
        if start_obj >= 0 and end_obj > start_obj:
            data = _loads_json(cleaned[start_obj : end_obj + 1])
            if not isinstance(data, dict):
                data = None

    items = []
    title = ""
    if isinstance(data, dict):
        title = str(data.get("title") or "").strip()
        raw_items = data.get("questions") or data.get("items") or data.get("quiz")
        if isinstance(raw_items, list):
            items = raw_items
    if not items:
        cleaned = (raw or "").strip()
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start >= 0 and end > start:
            parsed = _loads_json(cleaned[start : end + 1])
            if isinstance(parsed, list):
                items = parsed

    one_based = False
    nums = []
    for row in items:
        if isinstance(row, dict) and isinstance(row.get("answer"), int):
            nums.append(row.get("answer"))
    if nums and min(nums) >= 1 and max(nums) <= 4 and 0 not in nums:
        one_based = True

    questions = []
    seen = set(blocked)
    for i, row in enumerate(items):
        if not isinstance(row, dict):
            continue
        q = str(row.get("q") or row.get("question") or "").strip()
        choices = row.get("choices") or row.get("options") or []
        if not isinstance(choices, list):
            continue
        choices = [str(c).strip() for c in choices if str(c).strip()]
        if len(choices) > 4:
            choices = choices[:4]
        if len(choices) != 4:
            continue
        answer = row.get("answer")
        if isinstance(answer, str) and answer.strip().isdigit():
            answer = int(answer.strip())
        if isinstance(answer, str):
            needle = answer.strip()
            answer = next((idx for idx, c in enumerate(choices) if c == needle), None)
        if not isinstance(answer, int):
            continue
        if one_based:
            answer -= 1
        elif answer == 4:
            answer = 3
        if answer < 0 or answer > 3:
            continue
        why = str(row.get("why") or row.get("explain") or "").strip()
        topic = str(row.get("topic") or "Python").strip() or "Python"
        q, code = _normalize_question_code(q, str(row.get("code") or "").strip())
        key = _norm_q(q)
        if not q or key in seen:
            continue
        seen.add(key)
        questions.append(
            {
                "id": "ai-%s-%s" % (i, abs(hash(key)) % 10000),
                "topic": topic[:40],
                "q": q,
                "code": code,
                "choices": choices,
                "answer": answer,
                "why": why or "См. правильный вариант.",
            }
        )
        if len(questions) >= count:
            break

    if not questions:
        return {}
    if not title:
        title = "Тест · %s" % len(questions)
    return {"title": title[:48], "questions": questions}


def build_quiz_verdict_prompt(
    title: str, items, subject: str = "python", level: str = "B1"
) -> str:
    lines = []
    ok_n = 0
    for i, row in enumerate(items or [], 1):
        if not isinstance(row, dict):
            continue
        q = str(row.get("q") or "").strip()[:240]
        if not q:
            continue
        ok = bool(row.get("ok"))
        if ok:
            ok_n += 1
        mark = "OK" if ok else "MISS"
        topic = str(row.get("topic") or "").strip()[:40]
        yours = str(row.get("yours") or "").strip()[:220]
        expected = str(row.get("expected") or "").strip()[:220]
        lines.append(
            f"{i}. [{mark}] {topic} — {q}\n   chose: {yours}\n   need: {expected}"
        )
        if len(lines) >= 30:
            break
    body = "\n".join(lines) or "(no answers)"
    total = len(lines)
    subject = normalize_quiz_subject(subject)
    if subject == "english":
        level = normalize_english_level(level)
        quiz_label = title or f"English · {level}"
        role = f"English teacher assessing CEFR {level} via a multiple-choice quiz."
        bar = (
            f"Bar: solid {level} grammar/vocabulary/usage for this level. "
            "Pass if core patterns mostly held; fail if level-appropriate basics are missing."
        )
        probe = "what a live {level} check would probe in grammar and vocab"
    else:
        quiz_label = title or "Middle Python"
        role = "Middle Python interviewer. A candidate finished a screening QUIZ, not a live call."
        bar = (
            "Bar: Middle backend Python. Not Intern, not Staff. "
            "Pass if core topics mostly held; fail if GIL/concurrency, transactions, HTTP, structures are weak."
        )
        probe = "what a live Middle screen would probe"
    return f"""You are a {role}
Decide: with THESE answers, would you pass them to the next step?

Quiz: {quiz_label}
Score in the log: {ok_n}/{total} correct.

Answers:
{body}

{bar}
Fail (reject) if most answers are wrong or core gaps show up.

List where the answer could be stronger — focus on misses and thin correct picks.
Include 3–8 improvements for the worst gaps only.
Do not invent questions that were not in the log.

Russian only in title, summary, better, why. JSON only, no markdown.

{{
  "verdict": "hire" or "reject",
  "title": "short verdict line",
  "summary": "3–6 sentences: pass or not, which topics killed or saved them, {probe}",
  "improvements": [
    {{
      "q": "question, shortened",
      "better": "what a stronger answer would cover",
      "why": "why this gap matters, one or two sentences"
    }}
  ]
}}
"""


def parse_quiz_verdict(raw: str) -> dict:
    data = _extract_json_object(raw or "") or {}
    if not isinstance(data, dict):
        data = {}
    verdict = str(data.get("verdict") or "").strip().lower()
    if verdict not in ("hire", "reject"):
        text = (raw or "").lower()
        if "hire" in text or "берём" in text or "пройден" in text:
            verdict = "hire"
        else:
            verdict = "reject"
    title = str(data.get("title") or "").strip()
    summary = str(data.get("summary") or data.get("text") or "").strip()
    if not title:
        title = "Нам отклик зашёл" if verdict == "hire" else "Пока не в этот раз"
    if not summary:
        return {}
    improvements = []
    raw_imp = data.get("improvements")
    if isinstance(raw_imp, list):
        for row in raw_imp:
            if not isinstance(row, dict):
                continue
            q = str(row.get("q") or "").strip()
            better = str(row.get("better") or row.get("expected") or "").strip()
            if not q or not better:
                continue
            improvements.append(
                {
                    "q": q[:240],
                    "better": better[:500],
                    "why": str(row.get("why") or "").strip()[:400],
                }
            )
            if len(improvements) >= 10:
                break
    return {
        "verdict": verdict,
        "title": title[:80],
        "summary": summary[:2000],
        "improvements": improvements,
    }


def build_quiz_explain_prompt(
    item,
    mode: str = "detail",
    subject: str = "python",
    level: str = "B1",
    previous: str = "",
) -> str:
    subject = normalize_quiz_subject(subject)
    q = str((item or {}).get("q") or "").strip()[:400]
    topic = str((item or {}).get("topic") or "").strip()[:80]
    code = str((item or {}).get("code") or "").strip()[:800]
    why = str((item or {}).get("why") or "").strip()[:400]
    yours = str((item or {}).get("yours") or "").strip()[:220]
    expected = str((item or {}).get("expected") or "").strip()[:220]
    choices = (item or {}).get("choices") or []
    if isinstance(choices, list):
        choices = [str(c).strip() for c in choices if str(c).strip()][:4]
    choices_text = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(choices)) or "(нет)"

    if subject == "english":
        level = normalize_english_level(level)
        domain = f"English grammar/vocabulary at CEFR {level}"
    else:
        domain = "Middle Python"

    if mode == "alt":
        task = (
            "The learner already saw an explanation (below). Give a DIFFERENT explanation "
            "from another angle: analogy, step-by-step logic, or a tiny example. "
            "Do not repeat the previous text."
        )
        prev_block = f"\nPrevious explanation (do not repeat):\n{previous[:2000]}\n"
    else:
        task = (
            "Explain in simple words WHY the correct answer is right and why the chosen answer is wrong. "
            "Use short sentences, no jargon unless you immediately explain it."
        )
        prev_block = ""

    code_block = f"\nCode:\n{code}\n" if code else ""
    return f"""You are a patient tutor for a multiple-choice quiz ({domain}).

Question topic: {topic or "general"}
Question: {q}
{code_block}
Options:
{choices_text}

Learner chose: {yours or "?"}
Correct answer: {expected or "?"}
Short note from the quiz: {why or "(none)"}
{prev_block}
{task}

Write in Russian, 4–8 short sentences, plain language. No markdown, no JSON, no bullet list — just flowing text.
"""


def parse_quiz_explain(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    text = re.sub(r"^```(?:[\w+-]+)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text).strip()
    data = _extract_json_object(text)
    if isinstance(data, dict):
        for key in ("text", "explanation", "explain", "answer", "content"):
            val = str(data.get(key) or "").strip()
            if val:
                return val[:4000]
    return text[:4000]
