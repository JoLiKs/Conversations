def _p(*parts):
    return {"type": "p", "text": "\n\n".join(parts)}


def _h(text):
    return {"type": "h", "text": text}


def _ul(*items):
    return {"type": "ul", "points": list(items)}


def _code(src):
    return {"type": "code", "src": src.strip("\n")}


def _note(text):
    return {"type": "note", "text": text}


def _table(headers, rows):
    return {"type": "table", "headers": headers, "rows": rows}


def _topic(tid, title, blurb, blocks):
    chunks = [title, blurb]
    for block in blocks:
        kind = block.get("type")
        if kind in ("p", "h", "note"):
            chunks.append(block.get("text") or "")
        elif kind == "ul":
            chunks.extend(block.get("points") or [])
        elif kind == "code":
            chunks.append(block.get("src") or "")
        elif kind == "table":
            chunks.extend(block.get("headers") or [])
            for row in block.get("rows") or []:
                chunks.extend(row)
    return {
        "id": tid,
        "title": title,
        "blurb": blurb,
        "blocks": blocks,
        "search": " ".join(chunks).lower(),
    }


GROUPS = [
    {
        "id": "runtime",
        "title": "Рантайм и язык",
        "topics": [
            _topic(
                "cpython",
                "CPython: как выполняется код",
                "Байткод, интерпретатор, компиляция .py → .pyc",
                [
                    _p(
                        "CPython — эталонная реализация. Исходник компилируется в байткод (.pyc в __pycache__), его исполняет стековая машина ceval. Это не JVM: нет JIT из коробки, типы проверяются в рантайме."
                    ),
                    _h("Что ждут на Middle"),
                    _ul(
                        "Разница compile / interpret / execute: ast.parse → compile → exec.",
                        "dis.dis(func) показывает байткод. Полезно, когда спорят про «что быстрее: x or y».",
                        "CPython ≠ PyPy ≠ Jython. PyPy даёт JIT, но другой runtime и хуже C-extensions.",
                        "GIL живёт именно в CPython. Это не свойство языка Python.",
                    ),
                    _code(
                        """
import dis

def add(a, b):
    return a + b

dis.dis(add)
"""
                    ),
                    _note(
                        "На собесе не надо цитировать цепочки опкодов. Достаточно: «Python компилирует в байткод, CPython его интерпретирует, узкие места смотрим через dis и profiler, а не угадываем»."
                    ),
                ],
            ),
            _topic(
                "gil",
                "GIL",
                "Почему потоки не ускоряют CPU-bound",
                [
                    _p(
                        "Global Interpreter Lock — мьютекс, который в каждый момент времени держит только один поток, исполняющий байткод CPython. Нужен, чтобы упростить управление памятью (refcount) и сделать сам интерпретатор потокобезопасным."
                    ),
                    _h("Что из этого следует"),
                    _ul(
                        "CPU-bound (чистый Python, счёт, парсинг, крипт в чистом Python) — threading почти не даёт ускорения, часто даже чуть медленнее из‑за переключений.",
                        "I/O-bound (сеть, диск, ожидание БД) — GIL отпускается на I/O, потоки полезны.",
                        "C-расширения (numpy, hashlib, regex в C, lxml, zlib) могут отпускать GIL на время тяжёлой работы в C.",
                        "Несколько процессов (multiprocessing, gunicorn workers) — у каждого свой интерпретатор и свой GIL. Так масштабируют CPU.",
                    ),
                    _h("Как обойти"),
                    _ul(
                        "multiprocessing / ProcessPoolExecutor — отдельные процессы, своя память, сериализация аргументов через pickle.",
                        "Вынести CPU в C/Rust-расширение или в сервис.",
                        "asyncio — не снимает GIL. Это кооперативная конкурентность для I/O в одном потоке.",
                    ),
                    _code(
                        """
# CPU-bound: процессы, не потоки
from concurrent.futures import ProcessPoolExecutor

def crunch(n):
    return sum(i * i for i in range(n))

with ProcessPoolExecutor() as pool:
    list(pool.map(crunch, [10_000_000] * 4))
"""
                    ),
                    _note(
                        "Частая ловушка: «asyncio обходит GIL». Нет. asyncio не параллелит CPU. Ещё: dict в CPython потокобезопасен на уровне одной операции благодаря GIL, но read-modify-write (d[k] += 1) — гонка. Нужен Lock."
                    ),
                ],
            ),
            _topic(
                "memory-gc",
                "Память и сборка мусора",
                "refcount, циклы, поколения, intern",
                [
                    _p(
                        "Основной механизм — подсчёт ссылок. Когда счётчик объекта падает до нуля, он удаляется сразу. Циклические ссылки (a.x = b; b.y = a) refcount не ловит — их периодически собирает generational GC (модуль gc)."
                    ),
                    _h("Поколения"),
                    _ul(
                        "Молодые объекты умирают чаще. gc делит кучу на поколения: чаще сканирует молодые.",
                        "gc.disable() почти никогда не нужен в проде. Имеет смысл знать, что сборка циклов может дать паузу.",
                        "Слабые ссылки (weakref) не увеличивают refcount — кэш, наблюдатели, каноникализация.",
                    ),
                    _h("Интернирование и мелкие объекты"),
                    _ul(
                        "Малые int (примерно −5…256) и некоторые строки интернируются: is может случайно совпасть.",
                        "Поэтому сравнивают значения через ==, идентичность — через is, и is оставляют для None, True, синглтонов и sentinel.",
                        "Слоты (__slots__) убирают __dict__ у экземпляра, экономят память на миллионах объектов и чуть ускоряют доступ к атрибуту.",
                    ),
                    _code(
                        """
a = 256
b = 256
a is b          # часто True: interned int

x = 257
y = 257
x == y          # True
x is y          # не полагаться

sentinel = object()
value = data.get("k", sentinel)
if value is sentinel:
    ...
"""
                    ),
                    _note(
                        "Утечки в CPython чаще всего: цикл с __del__, глобальный кэш без вытеснения, замыкание, которое держит большой объект, необработанный executor/session."
                    ),
                ],
            ),
            _topic(
                "mutability",
                "Мутабельность, hash, is / ==",
                "Почему список нельзя класть в set, а кортеж — можно",
                [
                    _p(
                        "Объект хэшируем, если его hash стабилен, пока он живёт в dict/set. Мутабельные коллекции по умолчанию не хэшируются: изменился список — сломалась корзина таблицы."
                    ),
                    _ul(
                        "list, dict, set — мутабельные, unhashable.",
                        "tuple и frozenset — хэшируемы, только если хэшируемо содержимое. tuple([1, [2]]) уже не хэш.",
                        "== сравнивает значение. is сравнивает идентичность (один объект в памяти).",
                        "Переопределяя __eq__, почти всегда надо переопределять __hash__ или явно ставить __hash__ = None.",
                    ),
                    _code(
                        """
d = {}
d[(1, 2)] = "ok"
# d[[1, 2]] = "no"   # TypeError: unhashable type: 'list'

class User:
    def __init__(self, uid):
        self.uid = uid
    def __eq__(self, other):
        return isinstance(other, User) and self.uid == other.uid
    def __hash__(self):
        return hash(self.uid)
"""
                    ),
                    _note(
                        "Default-аргумент-мутабельный — классика: def f(xs=[]): xs.append(1). Дефолт создаётся один раз. Пишут def f(xs=None): xs = [] if xs is None else xs."
                    ),
                ],
            ),
        ],
    },
    {
        "id": "structs",
        "title": "Структуры данных",
        "topics": [
            _topic(
                "sequences",
                "list, tuple, array, deque",
                "Амортизированный append, когда deque лучше списка",
                [
                    _p(
                        "list в CPython — динамический массив указателей. Индексация O(1), append в конец амортизированно O(1), insert/pop(0) — O(n), потому что нужно сдвинуть хвост."
                    ),
                    _ul(
                        "tuple — фиксированная последовательность. Чуть дешевле по памяти, можно хэшировать, сигнал «это не меняют».",
                        "deque — двусвязный блок: append/pop слева и справа O(1). Индексация в середине O(n). Очередь, скользящее окно, BFS.",
                        "array.array и memoryview — когда нужны однотипные числа и меньше оверхеда объектов Python.",
                        "Нарезка lst[a:b] копирует. Для больших кусков думают про memoryview или индексы без копии.",
                    ),
                    _h("Сложность, которую ждут наизусть"),
                    _table(
                        ["Операция", "list", "deque"],
                        [
                            ["доступ по индексу", "O(1)", "O(n) в середине"],
                            ["append / pop справа", "O(1)*", "O(1)"],
                            ["popleft / insert(0)", "O(n)", "O(1)"],
                            ["проверка in", "O(n)", "O(n)"],
                        ],
                    ),
                    _note(
                        "* амортизированно: иногда list растёт и копируется. Для очереди задач в памяти — deque, не list."
                    ),
                ],
            ),
            _topic(
                "dicts-sets",
                "dict и set",
                "Хэш-таблица, коллизии, insertion order",
                [
                    _p(
                        "dict — хэш-таблица: ключ → hash → корзина. Средний lookup O(1), худший (патологические коллизии) ближе к O(n). С 3.7 сохраняется порядок вставки — это часть языка."
                    ),
                    _ul(
                        "set устроен похоже, хранит только ключи. in для set/dict — O(1) среднее, для list — O(n).",
                        "Ключ обязан быть хэшируемым. Пользовательский класс: согласованные __hash__ и __eq__.",
                        "collections.Counter, defaultdict, ChainMap, OrderedDict (нужен, только если важен reorder, не сам порядок вставки).",
                        "dict.keys()/values()/items() — динамические view, не снимок. list(d) если нужен стабильный список.",
                    ),
                    _code(
                        """
from collections import defaultdict, Counter

idx = defaultdict(list)
idx["py"].append("gil")

Counter("mississippi")  # Counter({'i': 4, 's': 4, ...})

# слияние 3.9+
defaults = {"timeout": 5}
user = {"timeout": 15, "retries": 2}
settings = defaults | user
"""
                    ),
                    _note(
                        "Не итерируйте dict и не удаляйте из него ключи в том же цикле. Соберите ключи отдельно или идите по list(d)."
                    ),
                ],
            ),
            _topic(
                "complexity",
                "Сложность и выбор структуры",
                "Что брать под поиск, очередь, топ-N, уникальность",
                [
                    _p(
                        "Middle должен не «знать Big-O ради Big-O», а выбирать структуру под операцию, которой будет много."
                    ),
                    _ul(
                        "Много проверок «уже видели?» — set, не list.",
                        "Ключ → значение — dict. Составной ключ — tuple.",
                        "FIFO/очередь — deque. Стек — list (append/pop с конца).",
                        "Топ-K, приоритет — heapq (двоичная куча). nsmallest/nlargest для разового топа.",
                        "Нужен порядок ключей и частые вставки в середину — не list+index, а dict (3.7+) или отдельные структуры.",
                    ),
                    _code(
                        """
import heapq

# K самых дешёвых
heapq.nsmallest(3, items, key=lambda x: x.price)

# онлайн-топ: куча размера K
heap = []
for x in stream:
    if len(heap) < K:
        heapq.heappush(heap, x)
    else:
        heapq.heappushpop(heap, x)
"""
                    ),
                ],
            ),
        ],
    },
    {
        "id": "functions",
        "title": "Функции, итерации, ООП",
        "topics": [
            _topic(
                "closures",
                "Функции, LEGB, замыкания",
                "Поздняя привязка в цикле, nonlocal",
                [
                    _p(
                        "Поиск имени: Local → Enclosing → Global → Builtins. Присваивание без global/nonlocal создаёт локальную переменную. Отсюда классика «внутри функции x += 1 ломается, хотя x снаружи есть»."
                    ),
                    _h("Замыкание"),
                    _p(
                        "Внутренняя функция захватывает переменные внешней. Захватывается не значение в момент создания, а сама ячейка. Поздняя привязка: все лямбды в цикле видят последнее i."
                    ),
                    _code(
                        """
def make_multipliers():
    return [lambda x, i=i: x * i for i in range(3)]  # i=i фиксирует

def counter():
    n = 0
    def inc():
        nonlocal n
        n += 1
        return n
    return inc
"""
                    ),
                    _note(
                        "Фабрика функций с состоянием — нормальный приём. Если состояния много и есть инварианты, честнее класс."
                    ),
                ],
            ),
            _topic(
                "decorators",
                "Декораторы",
                "Обёртка, functools.wraps, декоратор с параметрами",
                [
                    _p(
                        "Декоратор — функция (или класс), которая принимает вызываемое и возвращает другое вызываемое. @dec над def f эквивалентно f = dec(f) после определения."
                    ),
                    _ul(
                        "Всегда wraps(fn): иначе __name__, __doc__, сигнатура для inspect/FastAPI ломаются.",
                        "Декоратор с аргументами — фабрика: @retry(3) это retry(3)(fn).",
                        "Порядок: нижний применяется первым. @a @b def f → f = a(b(f)).",
                        "Класс как декоратор: экземпляр с __call__.",
                    ),
                    _code(
                        """
from functools import wraps

def retry(times):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            last = None
            for _ in range(times):
                try:
                    return fn(*args, **kwargs)
                except Exception as exc:
                    last = exc
            raise last
        return wrapper
    return deco
"""
                    ),
                    _note(
                        "На Middle ждут, что вы напишете декоратор с параметрами и объясните, зачем wraps. Не ждут свой DI-фреймворк."
                    ),
                ],
            ),
            _topic(
                "generators",
                "Итераторы и генераторы",
                "Протокол итерации, yield, генераторные выражения",
                [
                    _p(
                        "Итератор — объект с __next__, бросающий StopIteration. Итерируемое отдаёт итератор через __iter__. for x in xs вызывает iter(xs) и next, пока не StopIteration."
                    ),
                    _ul(
                        "Генератор — функция с yield. Ленивый: значения считаются по запросу, состояние живёт между вызовами.",
                        "Генератор исчерпывается один раз. list(gen) / второй for — пусто, если не создать заново.",
                        "yield from subgen делегирует вложенному генератору.",
                        "Генераторное выражение (x*x for x in xs) — ленивое. Списочное [x*x for x in xs] — сразу в памяти.",
                    ),
                    _code(
                        """
def chunks(items, n):
    buf = []
    for x in items:
        buf.append(x)
        if len(buf) == n:
            yield buf
            buf = []
    if buf:
        yield buf
"""
                    ),
                    _note(
                        "Большой файл, большой SQL-курсор, поток событий — генератор. Нужны индексы и повторный проход — список."
                    ),
                ],
            ),
            _topic(
                "context-managers",
                "Контекстные менеджеры",
                "with, __enter__/__exit__, contextlib",
                [
                    _p(
                        "with гарантирует, что ресурс закроют даже при исключении. Файл, соединение, блокировка, транзакция, временная смена директории — типичные случаи."
                    ),
                    _code(
                        """
class Atomic:
    def __init__(self, conn):
        self.conn = conn
    def __enter__(self):
        return self.conn
    def __exit__(self, exc_type, exc, tb):
        if exc_type:
            self.conn.rollback()
        else:
            self.conn.commit()
        # False / None — не глотать исключение

from contextlib import contextmanager

@contextmanager
def atomic(conn):
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
"""
                    ),
                    _ul(
                        "__exit__ возвращает True, если хочет подавить исключение. Обычно не подавляют.",
                        "ExitStack / AsyncExitStack — когда набор ресурсов динамический.",
                        "async with — асинхронный менеджер: __aenter__/__aexit__.",
                    ),
                ],
            ),
            _topic(
                "oop",
                "ООП: MRO, super, дескрипторы, slots",
                "C3-линеаризация и как работает property",
                [
                    _h("MRO"),
                    _p(
                        "Поиск атрибута идёт по Method Resolution Order. В новом стиле это C3-линеаризация: Class.__mro__. super() — не «родитель», а следующий класс в MRO. Поэтому cooperative multiple inheritance работает, только если все в цепочке вызывают super()."
                    ),
                    _h("Дескрипторы"),
                    _p(
                        "Объект с __get__/__set__/__delete__, лежащий на классе. property, classmethod, staticmethod, функции (у них __get__, поэтому становятся bound method) — дескрипторы. Data descriptor (__set__) побеждает значение в __dict__ экземпляра."
                    ),
                    _h("slots"),
                    _ul(
                        "__slots__ = (\"x\", \"y\") — нет __dict__, нельзя навесить произвольный атрибут, меньше памяти.",
                        "Наследование: у потомка снова появляется __dict__, если он сам не объявил slots.",
                    ),
                    _code(
                        """
class Celsius:
    def __init__(self, v=0.0):
        self._v = v
    def __get__(self, obj, owner):
        if obj is None:
            return self
        return self._v
    def __set__(self, obj, value):
        if value < -273.15:
            raise ValueError("below absolute zero")
        self._v = value
"""
                    ),
                    _note(
                        "Метаклассы на Middle достаточно объяснить одной фразой: «класс класса, вмешивается в создание типа». Писать свой почти никогда не надо — dataclasses, ABC, Enum закрывают 95% случаев."
                    ),
                ],
            ),
            _topic(
                "typing",
                "Типизация",
                "Что писать, чтобы это было полезно, а не для галочки",
                [
                    _p(
                        "Аннотации в рантайме не проверяются (если нет pydantic/beartype). Их читают IDE, mypy/pyright и FastAPI. Middle должен уметь выразить составные типы, а не расставить Any везде."
                    ),
                    _ul(
                        "list[int], dict[str, User], tuple[int, str], X | None (3.10+).",
                        "Protocol — структурная типизация («есть метод close()»), вместо жёсткого ABC.",
                        "TypedDict — JSON-подобные словари с известными ключами.",
                        "Generic / TypeVar — редко, когда пишете свою коллекцию или репозиторий.",
                        "cast, # type: ignore — запах. Лучше сузить тип через isinstance.",
                    ),
                    _code(
                        """
from typing import Protocol

class Closeable(Protocol):
    def close(self) -> None: ...

def shutdown(res: Closeable) -> None:
    res.close()
"""
                    ),
                ],
            ),
        ],
    },
    {
        "id": "concurrency",
        "title": "Конкурентность",
        "topics": [
            _topic(
                "threads-processes",
                "Потоки и процессы",
                "Когда ThreadPool, когда ProcessPool, как не потерять исключения",
                [
                    _table(
                        ["", "threading", "multiprocessing"],
                        [
                            ["Память", "общая", "раздельная, pickle"],
                            ["GIL", "мешает CPU", "свой GIL на процесс"],
                            ["Старт", "дешёвый", "дороже"],
                            ["Падение", "уронит процесс", "изолированнее"],
                            ["Задача", "I/O, блокировки SDK", "CPU, изоляция"],
                        ],
                    ),
                    _ul(
                        "ThreadPoolExecutor — I/O, обёртки над синхронными клиентами.",
                        "ProcessPoolExecutor — CPU. Аргументы и результат должны pickle-иться. Логи, lock'и, соединения из родителя не тащить.",
                        "future.result() пробрасывает исключение из воркера. map без потребления может «проглотить» позднюю ошибку — лучше as_completed.",
                        "Общая переменная между потоками — Lock / RLock. Между процессами — multiprocessing.Queue, Manager (медленнее), или внешняя очередь (Redis).",
                    ),
                    _note(
                        "Демон-потоки умрут вместе с процессом, не дождавшись finally. Для пулов — shutdown(wait=True) или with Executor()."
                    ),
                ],
            ),
            _topic(
                "asyncio",
                "asyncio",
                "Корутины, event loop, gather, задачи, чем это не потоки",
                [
                    _p(
                        "Один поток, цикл событий: пока корутина ждёт I/O, цикл переключается на другую. Кооперативно: если занять CPU на секунду в корутине, всё застопорится. GIL при этом никуда не делся."
                    ),
                    _h("Базовые примитивы"),
                    _ul(
                        "async def — корутина. Её нужно await или завернуть в Task.",
                        "await точка передачи управления. Без await корутина не запустится.",
                        "asyncio.create_task — запустить параллельно в том же цикле.",
                        "gather — дождаться набора. return_exceptions=True, если одна ошибка не должна убивать остальные.",
                        "wait / TaskGroup (3.11+) — структурированная конкурентность, отмена siblings при падении.",
                        "Semaphore — ограничить параллелизм к БД/HTTP (иначе убьёте пул соединений).",
                    ),
                    _code(
                        """
import asyncio

async def fetch_all(urls, client):
    sem = asyncio.Semaphore(20)

    async def one(url):
        async with sem:
            return await client.get(url)

    results = await asyncio.gather(
        *(one(u) for u in urls),
        return_exceptions=True,
    )
    return results
"""
                    ),
                    _h("Чего не делать"),
                    _ul(
                        "time.sleep, requests, синхронный ORM в корутине — блокируют loop. Для sync-кода: asyncio.to_thread (3.9+) или executor.",
                        "Создавать новый loop на каждый запрос в уже бегущем приложении.",
                        "Путать конкурентность (перекрытие ожидания) и параллелизм (несколько CPU).",
                    ),
                ],
            ),
        ],
    },
    {
        "id": "db",
        "title": "Базы данных",
        "topics": [
            _topic(
                "indexes",
                "Индексы",
                "B-tree, составные, покрывающие, когда индекс вреден",
                [
                    _p(
                        "Индекс — отдельная структура, которая позволяет найти строки, не сканируя всю таблицу. Планировщик может взять индекс, bitmap-скан или seq scan — если таблица маленькая или предикат слабый, seq scan часто дешевле."
                    ),
                    _h("B-tree (по умолчанию в Postgres/InnoDB)"),
                    _ul(
                        "Сбалансированное дерево. Хорошо для =, <, >, BETWEEN, префиксного LIKE 'foo%', сортировки ORDER BY по ключу, JOIN по ключу.",
                        "Не помогает для LIKE '%foo' (нет префикса) — тут trigram/GIN.",
                        "Листья связаны: range-скан идёт по листьям, не прыгая по всей куче.",
                    ),
                    _h("Другие типы (Postgres)"),
                    _ul(
                        "Hash — только равенство. Узкая ниша.",
                        "GIN — составные значения: jsonb, массивы, полнотекст. Много ключей на строку.",
                        "GiST — геометрия, диапазоны, кастомные операторы.",
                        "BRIN — блочный min/max. Дёшево на огромных append-only таблицах, где физический порядок ≈ порядок ключа (время).",
                    ),
                    _h("Составной индекс (a, b, c)"),
                    _p(
                        "Работает слева направо. WHERE a = 1 AND b = 2 использует (a, b, c). WHERE b = 2 без a — нет, если нет отдельного индекса по b. Это правило самого левого префикса."
                    ),
                    _ul(
                        "ORDER BY a, b может пойти по индексу (a, b) без filesort.",
                        "WHERE a = 1 ORDER BY b — тот же (a, b).",
                        "Селективность: первым в составном ключе ставят колонку, которая сильнее сужает (часто равенство), не «просто PK».",
                    ),
                    _h("Покрывающий индекс"),
                    _p(
                        "Если все нужные колонки есть в индексе, движок не ходит в таблицу (index-only scan в Postgres, covering в InnoDB). В Postgres с 11 есть INCLUDE: ключ для поиска + «поклажа» для покрытия без влияния на порядок."
                    ),
                    _code(
                        """
-- поиск по user + покрытие created_at
CREATE INDEX ix_orders_user_created
    ON orders (user_id, created_at DESC);

-- Postgres: искать по email, не тащить email в порядок ключа
CREATE INDEX ix_users_email_covering
    ON users (email)
    INCLUDE (name, status);

-- частичный: только «живые» строки
CREATE INDEX ix_users_active_email
    ON users (email)
    WHERE deleted_at IS NULL;
"""
                    ),
                    _h("Когда индекс вреден"),
                    _ul(
                        "Каждая вставка/апдейт ключа обновляет индекс. Много вторичных индексов на write-heavy таблице — деградация записи.",
                        "Низкая селективность: boolean, статус из 3 значений. Часто бесполезен; частичный индекс WHERE status = 'open' — другое дело.",
                        "Функция на колонке в WHERE (LOWER(email)) не использует обычный индекс, нужен индекс по выражению: (LOWER(email)).",
                        "Неявное приведение типов: where id = '1' при id bigint может не взять индекс.",
                    ),
                    _h("Как проверяют"),
                    _ul(
                        "EXPLAIN (ANALYZE, BUFFERS) — seq scan vs index scan vs bitmap heap scan, actual rows vs estimate.",
                        "Расхождение estimate и actual — протухла статистика: ANALYZE.",
                        "Index-only scan требует видимости в visibility map; после массовых апдейтов помогает VACUUM.",
                    ),
                    _note(
                        "На Middle ждут: B-tree, leftmost prefix, почему индекс не взяли, покрывающий/частичный, и что EXPLAIN важнее гадания. Не ждут наизусть все 12 видов узлов планировщика."
                    ),
                ],
            ),
            _topic(
                "acid",
                "ACID",
                "Что реально обещает транзакция, а что — нет",
                [
                    _p(
                        "ACID описывает контракт транзакции. Это не «БД всегда правильная», а набор обещаний, если вы используете транзакции и подходящий уровень изоляции."
                    ),
                    _h("Atomicity — атомарность"),
                    _p(
                        "Все изменения транзакции либо видны целиком, либо не видны вовсе. Упал процесс посередине — откат. commit — точка невозврата для этой транзакции (дальше уже Durability)."
                    ),
                    _ul(
                        "Два UPDATE в одной транзакции: либо оба, либо ни одного.",
                        "Не путать с атомарностью одной SQL-команды: один UPDATE 1000 строк тоже атомарный, но без явной транзакции каждая команда — своя транзакция (autocommit).",
                    ),
                    _h("Consistency — согласованность"),
                    _p(
                        "Самое скользкое слово. Движок гарантирует ограничения схемы: PK, FK, UNIQUE, CHECK, NOT NULL. Инварианты предметки («баланс не отрицательный») БД сама не выведет — их кодируют ограничениями, триггерами или логикой в транзакции."
                    ),
                    _note(
                        "Consistency в ACID ≠ consistency в CAP. CAP говорит про реплики и сеть. ACID — про constrains и завершённость транзакции на одном узле (плюс то, что настроено в кластере)."
                    ),
                    _h("Isolation — изоляция"),
                    _p(
                        "Параллельные транзакции не должны ломать друг другу картину мира сильнее, чем позволяет выбранный уровень. Без изоляции: грязные чтения, потерянные апдейты, фантомы. Подробности — в блоке про уровни."
                    ),
                    _h("Durability — долговечность"),
                    _p(
                        "После успешного commit данные переживут краш процесса и (при нормальной настройке) краш питания. Обычно это WAL/redo log + fsync. group commit пакует несколько коммитов в один flush."
                    ),
                    _ul(
                        "synchronous_commit = off в Postgres ускоряет, но можно потерять последние коммиты при краше — ослабленная durability.",
                        "Реплика асинхронная: primary закоммитил, replica ещё не получила — failover без защиты потеряет хвост. Это уже про durability кластера.",
                    ),
                    _h("Что ACID не обещает"),
                    _ul(
                        "Что бизнес-правило выполняется, если вы его не записали в constraint/транзакцию.",
                        "Что две транзакции на REPEATABLE READ не столкнутся с write skew — см. Serializable.",
                        "Что чтение без транзакции «увидит истину вселенной» — увидит то, что позволяет уровень и MVCC-снимок.",
                    ),
                ],
            ),
            _topic(
                "isolation",
                "Уровни изоляции",
                "Грязное чтение, фантомы, snapshot, write skew, SSI",
                [
                    _p(
                        "SQL-стандарт описывает, какие аномалии запрещены на уровне. Реализации отличаются: Postgres, например, не даёт dirty read даже на Read Uncommitted — он равен Read Committed."
                    ),
                    _h("Аномалии"),
                    _ul(
                        "Dirty read — прочитали незакоммиченное чужое изменение. Чужой ROLLBACK, у вас «призрачные» данные.",
                        "Non-repeatable read — в одной транзакции два SELECT одной строки дали разное: кто-то закоммитил UPDATE.",
                        "Phantom — повторный SELECT по условию вернул новые/пропавшие строки: кто-то закоммитил INSERT/DELETE.",
                        "Lost update — два человека прочитали баланс 100, оба написали 100+10, итог 110 вместо 120.",
                        "Write skew / serialization anomaly — каждый апдейт сам по себе валиден на своём снимке, вместе инвариант сломан (два врача дежурят, оба ушли в отпуск, осталось 0).",
                    ),
                    _table(
                        ["Уровень", "Dirty", "Non-rep.", "Phantom", "Write skew"],
                        [
                            ["Read Uncommitted", "да*", "да", "да", "да"],
                            ["Read Committed", "нет", "да", "да", "да"],
                            ["Repeatable Read", "нет", "нет", "зависит**", "да"],
                            ["Serializable", "нет", "нет", "нет", "нет"],
                        ],
                    ),
                    _p(
                        "* в Postgres RU = RC, dirty read нет. ** в стандарте RR фантомы возможны; в Postgres RR опирается на снимок MVCC и фантомы для чистого SELECT почти закрыты, но write skew остаётся. Полный запрет аномалий — Serializable (SSI)."
                    ),
                    _h("Read Committed (дефолт Postgres)"),
                    _ul(
                        "Каждый SQL-оператор видит снимок на момент своего начала. Следующий SELECT в той же транзакции может увидеть уже чужой COMMIT.",
                        "Подходит для большинства веб-запросов: короткие транзакции, мало инвариантов между двумя чтениями.",
                        "Lost update при «прочитал → посчитал → записал» возможен. Лечится: UPDATE ... WHERE version = $old (optimistic), или SELECT FOR UPDATE.",
                    ),
                    _h("Repeatable Read / snapshot"),
                    _ul(
                        "Вся транзакция читает один снимок. Повторный SELECT той же строки стабилен.",
                        "Писать можно. Если строка с момента снимка уже изменена другим коммитом, при UPDATE получите сериализационную ошибку или будете ждать — зависит от движка. В Postgres: ошибка «could not serialize access due to concurrent update».",
                        "Write skew не ловится: оба прочитали «дежурных ≥ 2», оба обновили свою строку, инвариант умер.",
                    ),
                    _h("Serializable"),
                    _p(
                        "В Postgres это SSI (Serializable Snapshot Isolation): транзакции идут как snapshot, но движок отслеживает опасные зависимости rw и при риске аномалии абортит одну из них (SQLSTATE 40001). Приложение обязано повторить транзакцию."
                    ),
                    _ul(
                        "Нужен, когда инвариант живёт на нескольких строках: лимиты, уникальность «хотя бы один активный», бронирование слотов.",
                        "Дороже RC. Не ставят глобально «на всякий случай» без нагрузки и ретраев.",
                    ),
                    _h("Блокировки, которые реально используют"),
                    _code(
                        """
BEGIN;  -- по умолчанию READ COMMITTED

-- пессимистично: никто не изменит строку до COMMIT
SELECT * FROM accounts WHERE id = 42 FOR UPDATE;

-- оптимистично: версия в WHERE
UPDATE accounts
   SET balance = balance + 10,
       version = version + 1
 WHERE id = 42 AND version = 7;
-- rowcount = 0 → конфликт, ретрай

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
"""
                    ),
                    _ul(
                        "FOR UPDATE — исключительная блокировка строк. FOR SHARE — разделяемая. FOR UPDATE SKIP LOCKED — очереди воркеров: взять свободные задачи, не ждать чужих.",
                        "Deadlock: A держит 1 ждёт 2, B наоборот. Движок убивает одну транзакцию. Порядок блокировок в коде должен быть стабильным.",
                        "Долгая транзакция на RR/Serializable держит снимок — VACUUM не может вычистить мёртвые кортежи, раздувается таблица (bloat).",
                    ),
                    _note(
                        "Эталонный ответ Middle: назвать 4 уровня, 3 классические аномалии + lost update и write skew, сказать дефолт Postgres (RC), чем RR/snapshot отличается, зачем FOR UPDATE, и что Serializable требует ретрая по 40001."
                    ),
                ],
            ),
            _topic(
                "tx-mvcc",
                "Транзакции и MVCC",
                "Снимки версий строк, WAL, autocommit, пул соединений",
                [
                    _p(
                        "Postgres и InnoDB не копируют всю БД на каждое чтение. MVCC: у строки несколько версий (xmin/xmax в Postgres). Читатель видит версию, видимую его снимку, и не блокирует писателя на обычном SELECT."
                    ),
                    _ul(
                        "Писатели блокируют писателей одной строки. Читатели обычного SELECT писателей не ждут.",
                        "UPDATE в Postgres создаёт новую версию строки. Старую вычищает VACUUM, когда её никто не видит.",
                        "Hot rows (счётчик, баланс одного аккаунта) — сериализация апдейтов этой строки. Шардинг/очередь/агрегаты, если TPS высокий.",
                    ),
                    _h("Практика транзакций в приложении"),
                    _ul(
                        "Держать транзакцию короткой: не ходить в HTTP внутри BEGIN…COMMIT.",
                        "autocommit: каждый statement — транзакция. Явный BEGIN, когда несколько изменений — один инвариант.",
                        "Пул (PgBouncer, SQLAlchemy QueuePool): соединение ≠ запрос. Не тащить connection/session между потоками. В async — async pool, не sync psycopg в to_thread бездумно на весь пул.",
                        "Один session ORM на запрос/единицу работы. Не глобальный Singleton-session.",
                    ),
                    _note(
                        "Идемпотентность ретрая: если клиент не знает, прошёл ли COMMIT (сеть оборвалась), повтор INSERT без ключа идемпотентности создаст дубль. Нужны idempotency key / уникальный constraint."
                    ),
                ],
            ),
            _topic(
                "sql",
                "SQL: JOIN, N+1, EXPLAIN",
                "Как не убить БД из ORM",
                [
                    _h("JOIN"),
                    _ul(
                        "INNER — только совпадения. LEFT — все слева, справа NULL если нет пары. Не путать с WHERE на правой таблице: условие в WHERE после LEFT превращает его в INNER.",
                        "Вложенные циклы / hash join / merge join выбирает планировщик по статистике и индексам. «Я бы nested loop» на собесе слабо; лучше «смотреть EXPLAIN».",
                    ),
                    _h("N+1"),
                    _p(
                        "Список заказов + для каждого SELECT клиента. 1+N запросов. Лечится JOIN, IN / = ANY, или eager load ORM (selectinload / joinedload). selectinload — второй запрос WHERE id IN (...), часто стабильнее joinedload на коллекциях (нет декартова взрыва)."
                    ),
                    _h("EXPLAIN"),
                    _ul(
                        "Смотреть Seq Scan на большой таблице с селективным WHERE — кандидата в индекс.",
                        "Nested Loop с огромным actual rows внутри — оценка кардинальности, статистика, или нужен другой JOIN/индекс.",
                        "Sort / HashAggregate на больших объёмах — work_mem, или индекс под ORDER BY.",
                    ),
                    _code(
                        """
EXPLAIN (ANALYZE, BUFFERS)
SELECT o.id, u.email
  FROM orders o
  JOIN users u ON u.id = o.user_id
 WHERE o.status = 'paid'
   AND o.created_at >= now() - interval '7 days';
"""
                    ),
                ],
            ),
        ],
    },
    {
        "id": "backend",
        "title": "Бэкенд, сеть, качество",
        "topics": [
            _topic(
                "networking",
                "Сетевое взаимодействие",
                "TCP/UDP, HTTP на сокетах, TLS, таймауты, прокси",
                [
                    _p(
                        "На Middle ждут не зубрить OSI, а связать слои с тем, что ломается в проде: соединение, TLS, DNS, таймаут, повтор, прокси. «Сеть» — это не «у нас HTTP», а путь пакета до сервиса и обратно."
                    ),
                    _h("TCP и UDP"),
                    _ul(
                        "TCP — поток с установкой соединения, порядком и повторной передачей. HTTP/1.1, PostgreSQL, Redis обычно поверх TCP.",
                        "UDP — датаграммы без гарантий. DNS, QUIC/HTTP/3, часть стриминга и игр. Потеря пакета — проблема приложения, не транспорта.",
                        "Handshake TCP: SYN → SYN-ACK → ACK. Закрытие — FIN/ACK, полузакрытое состояние бывает. TIME_WAIT после активного close держит пару адрес:порт, чтобы запоздавшие пакеты не смешались с новым соединением.",
                        "Эфемерные порты клиента конечны. Короткие коннекты без keep-alive + TIME_WAIT → «не хватает сокетов».",
                    ),
                    _h("HTTP поверх TCP"),
                    _ul(
                        "Один TCP-коннект = одно соединение. HTTP/1.1 keep-alive переиспользует его на несколько запросов подряд (не параллельно, если нет пайплайна — его почти не используют).",
                        "HTTP/2 мультиплексирует стримы в одном TLS-коннекте. HTTP/3 (QUIC) — уже UDP, свой handshake и потеря пакетов без блокировки всего соединения.",
                        "Заголовки Connection, Host, Content-Length / chunked. Тело без длины — ломает прокси.",
                    ),
                    _h("TLS"),
                    _ul(
                        "Шифрование и проверка сервера (сертификат, цепочка, срок, имя/SAN). SNI говорит, какой сертификат отдать на одном IP.",
                        "Терминация: у приложения, у nginx/envoy, у cloud load balancer. Кто терминирует — тот видит plaintext и обязан обновлять сертификаты.",
                        "mTLS — клиент тоже показывает сертификат. Часто между сервисами, не до браузера.",
                    ),
                    _h("Имя, адрес, путь"),
                    _ul(
                        "DNS: имя → IP (и TTL). Упал DNS — «сайт лежит», хотя бэкенд жив. Кэш резолвера врёт дольше, чем кажется.",
                        "Обратный прокси / балансировщик: клиент видит один вход, сзади пул. Healthcheck, sticky, retry на 502 — отдельный слой, не «магия HTTP».",
                        "NAT и файрвол режут idle. Долгий простой сокет без keepalive приложения или TCP keepalive отвалится.",
                    ),
                    _h("Что писать в клиенте"),
                    _ul(
                        "Таймауты: connect, read, общий deadline. Без них воркер/корутина висит, пул кончается.",
                        "Повтор безопасен на GET и на идемпотентном POST (ключ). Слепой retry POST без ключа плодит оплату дважды.",
                        "Пул соединений (httpx/aiohttp/requests Session): не открывать TCP+TLS на каждый запрос.",
                        "WebSocket — длинное TCP/TLS с фреймами. Прокси должен уметь Upgrade; idle-таймаут nginx часто рвёт «молчаливые» сокеты.",
                    ),
                    _code(
                        """
import httpx

# connect / read / pool — разные оси
timeout = httpx.Timeout(connect=2.0, read=10.0, write=10.0, pool=5.0)
with httpx.Client(timeout=timeout, http2=True) as client:
    r = client.get("https://api.internal/v1/orders", headers={"X-Request-ID": rid})
    r.raise_for_status()
"""
                    ),
                    _note(
                        "Эталон Middle: TCP vs UDP, зачем keep-alive и пул, где TLS, зачем таймауты и идемпотентный retry, чем прокси отличается от приложения. Не ждут наизусть все флаги TCP_NODELAY."
                    ),
                ],
            ),
            _topic(
                "http",
                "HTTP и REST",
                "Идемпотентность, статусы, что класть в GET/POST",
                [
                    _ul(
                        "GET — безопасный и идемпотентный: не меняет состояние (в идеале), повтор без побочных эффектов. Нельзя «удалить через GET».",
                        "PUT — идемпотентная замена ресурса. POST — создание/действие, повтор может создать второй ресурс.",
                        "PATCH — частичное обновление. DELETE — идемпотентен: второй раз 404/204, но не «удалил дважды».",
                        "401 не аутентифицирован, 403 аутентифицирован, но нельзя, 404 нет ресурса (иногда специально вместо 403), 409 конфликт (версия, уникальность), 429 лимит, 422 ошибка валидации.",
                        "Идемпотентность POST: ключ Idempotency-Key, уникальный constraint, upsert.",
                    ),
                    _h("Сессии и JWT"),
                    _ul(
                        "Cookie-сессия на сервере — легко отозвать, нужно хранилище.",
                        "JWT access короткий + refresh. «Просто положить user в JWT на месяц» — нельзя отозвать, раздутый payload, утечка = полный доступ до exp.",
                    ),
                    _note(
                        "REST на Middle — про контракт и идемпотентность, не про «обязательно /users/1/orders вложенностью в 4 уровня»."
                    ),
                ],
            ),
            _topic(
                "cache",
                "Кэш и Redis",
                "Когда кэшировать, stampede, инвалидация",
                [
                    _p(
                        "Кэш — не источник истины. Источник — БД (или очередь). Кэш ускоряет чтение и снимает нагрузку, ценой устаревания."
                    ),
                    _ul(
                        "Cache-aside: прочитал кэш → miss → БД → записал кэш. Простой и частый.",
                        "TTL обязателен, если нет надёжной инвалидации.",
                        "Инвалидация по записи: удалить ключ (или версионировать). Сложнее, чем кажется: гонка «старый writer перезаписал новый кэш».",
                        "Thundering herd: ключ протух, 200 воркеров одновременно бьют в БД. Лечится lock вокруг пересчёта, singleflight, early refresh, stale-while-revalidate.",
                        "Redis: строки, хеши, списки, sorted set (лидерборды, отложенные задачи), SET NX PX как lock.",
                    ),
                    _note(
                        "Кэшировать пользовательские права надолго опасно. Кэшировать справочники и тяжёлые агрегаты — обычно да. Ключ обязан включать все измерения ответа (user, locale, version)."
                    ),
                ],
            ),
            _topic(
                "testing",
                "Тесты",
                "Что тестировать на Middle, фикстуры, границы",
                [
                    _ul(
                        "Юнит — чистая логика, без сети. Быстрые, детерминированные.",
                        "Интеграционные — реальная БД (тестконтейнер) или контракт API. Моки внешней HTTP, не моки собственного репозитория «чтобы зелёное».",
                        "Границы: пустой ввод, дубль уникального ключа, таймаут, 409, идемпотентный повтор.",
                        "pytest: фикстуры, monkeypatch точечно, parametrize на таблицу случаев.",
                        "Не тестировать, что ORM сгенерировал SQL, если можно проверить инвариант: после команды состояние такое-то.",
                    ),
                    _code(
                        """
import pytest

@pytest.mark.parametrize("raw,expected", [
    ("  10 ", 10),
    ("0", 0),
])
def test_parse_qty(raw, expected):
    assert parse_qty(raw) == expected

def test_parse_qty_rejects_empty():
    with pytest.raises(ValueError):
        parse_qty("")
"""
                    ),
                ],
            ),
            _topic(
                "perf",
                "Профилирование и типичные тормоза",
                "Сначала измерить, потом «оптимизировать»",
                [
                    _ul(
                        "cProfile / py-spy / scalene — кто жрёт CPU. Не гадать.",
                        "N+1 и seq scan — первая проверка, если «ручка медленная».",
                        "Синхронный I/O в async, или наоборот: 200 потоков с psycopg без пула.",
                        "Лишние копии больших list/bytes, JSON огромного дерева, сериализация в логах.",
                        "Преждевременный микрооптимизатор байткода без профиля — красный флаг, не плюс.",
                    ),
                    _p(
                        "Порядок: измерить latency и насыщение (CPU, IO, locks, pool). Найти 1–2 горячих места. Менять контракт/алгоритм/запрос. Снова измерить."
                    ),
                ],
            ),
            _topic(
                "errors",
                "Ошибки, логи, идемпотентность",
                "Что отличает аккуратного Middle от человека, который «просто except Exception»",
                [
                    _ul(
                        "Ловить конкретное. except Exception: log; raise или перевод в доменную ошибку. Не глотать.",
                        "Граница приложения: HTTP 4xx — вина клиента, 5xx — наша. В теле — стабильный code, не стектрейс наружу.",
                        "Логи: structured (json), request_id, не PII. exception once на границе, не на каждом слое заново.",
                        "Повторяемые джобы: at-least-once. Обработчик должен переживать повтор (уникальный ключ, upsert, outbox).",
                        "Таймауты на все исходящие вызовы. Без таймаута «повисший» downstream кладёт поток/корутину и потом пул.",
                    ),
                ],
            ),
        ],
    },
    {
        "id": "smm",
        "title": "SMM",
        "topics": [
            _topic(
                "smm-role",
                "Роль SMM и воронка",
                "Чем Middle отличается от «просто постить»",
                [
                    _p(
                        "SMM на Middle — не «человек, который выкладывает картинки». Это связка: цель бизнеса → аудитория → канал → сообщение → измерение. На собесе ждут, что вы умеете объяснить, зачем канал существует, а не перечислить сторис."
                    ),
                    _h("Воронка, которую стоит уметь нарисовать"),
                    _ul(
                        "Охват / внимание: reach, показы, частота. Ещё не продажи.",
                        "Интерес: переходы, сохранения, репосты, глубина просмотра, подписка.",
                        "Действие: заявка, покупка, регистрация. Здесь живут CPA, CR, ROMI.",
                        "Удержание: повторные покупки, LTV, база в Telegram/email — часто важнее разового охвата.",
                    ),
                    _h("Как ставят цель"),
                    _ul(
                        "Сначала KPI бизнеса (лиды, продажи, визиты в точку, найм), потом метрика канала.",
                        "«Набрать подписчиков» без качества — ловушка. Спрашивают: подписчики ради чего?",
                        "Разные каналы закрывают разные этапы: TikTok/Reels часто верх воронки, Telegram — прогрев и сервис, контекст/таргет — действие.",
                    ),
                    _note(
                        "Эталон: «канал — инструмент под задачу, не самоцель. Я выбираю метрику этапа воронки и не смешиваю охват с продажами»."
                    ),
                ],
            ),
            _topic(
                "smm-channels",
                "Каналы и форматы",
                "Telegram, VK, Meta, TikTok — зачем каждый",
                [
                    _ul(
                        "Telegram: прогрев, сервис, комьюнити, быстрые анонсы. Сильная доставляемость, слабый органический discovery. Реклама — Telegram Ads, посевы, нативная интеграция.",
                        "VK: СНГ, сообщества, клипы, таргет. Хорош, если аудитория уже там; не тащить «потому что надо быть везде».",
                        "Instagram/Reels: визуал, соцдоказательство, UGC. Органика нестабильна — без рекламы и креативов рост часто случайный.",
                        "TikTok: дешёвый тест гипотез на охват, жёсткий TTL ролика, другая сетка хуков. Не копировать Reels 1:1.",
                        "YouTube/Shorts: длинный хвост поиска, другой цикл производства.",
                    ),
                    _h("Что ждут в ответе"),
                    _ul(
                        "Где аудитория принимает решение, а не «где нам нравится вести».",
                        "Один фокусный канал + 1–2 поддерживающих лучше, чем тонкий слой на шести площадках.",
                        "Формат следует задаче: карусель-оффер, гайд, UGC-отзыв, разбор возражения, закулисье.",
                    ),
                ],
            ),
            _topic(
                "smm-content",
                "Контент-стратегия",
                "Рубрики, частота, UGC, не выгореть",
                [
                    _p(
                        "Стратегия — сетка смыслов, а не календарь ради календаря. Рубрики закрывают задачи: доверие, оффер, экспертность, соцдоказательство, развлечение."
                    ),
                    _ul(
                        "Пиллары (3–5 тем), не 40 разовых идей. Иначе команда не масштабируется.",
                        "Соотношение: прогрев / оффер / сервис. Классика 70/20/10 — не догма, но «только скидки» убивает охват, «только мемы» — кассу.",
                        "UGC и отзывы часто конвертят лучше студийного глянца. Бриф для клиента/сотрудника важнее фильтра.",
                        "Производство: пачки (batch), шаблоны, репурпоз одного сюжета на 3 формата.",
                        "Тон голоса: что можно шутить, что нельзя, как отвечаем на негатив — это тоже стратегия.",
                    ),
                    _note(
                        "Слабый ответ: «постим каждый день». Сильный: «частота = сколько успеваем делать качественно + сколько платформа отдаёт в охват. Мерим сохранения и заявки, не только выход»."
                    ),
                ],
            ),
            _topic(
                "smm-ads",
                "Таргет, пиксель, бюджет",
                "Как не сжечь деньги на тесте",
                [
                    _ul(
                        "Пиксель / events: pageview мало. Нужны lead, purchase, желательно value. Без события оптимизация кабинета слепая.",
                        "Структура: кампания (цель) → группы (аудитория/плейсмент) → объявления (креатив). Не 40 кампаний «на всякий».",
                        "Тест: меняют одну переменную. Сначала креатив при широкой аудитории, потом аудитории, потом оффер.",
                        "Learning phase: не дёргать кампанию каждые 3 часа. Дать статистику (зависит от кабинета, часто десятки событий).",
                        "Lookalike с мусорной базы (боты, старые лиды) размножает мусор.",
                        "Ретаргет без частоты — выжигает. Frequency cap, исключение покупателей, свежие креативы.",
                    ),
                    _h("Бюджет"),
                    _ul(
                        "Test budget отдельно от scaling. Победитель масштабируют постепенно: резкий x10 часто ломает обучение.",
                        "CBO vs ABO: уметь объяснить, когда отдаёте распределение кабинету, а когда фиксируете группы.",
                        "Единица решения — стоимость целевого действия и маржа, не «дешёвый клик».",
                    ),
                ],
            ),
            _topic(
                "smm-metrics",
                "Метрики",
                "CTR, CPC, CPM, CPA, ROMI, ER — что смотреть на каком этапе",
                [
                    _table(
                        ["Метрика", "О чём говорит", "Когда смотреть"],
                        [
                            ["CPM / reach", "цена внимания", "верх воронки, тест охвата"],
                            ["CTR / hook-rate", "креатив и оффер цепляют", "первые секунды, заголовок"],
                            ["CPC", "цена клика", "не цель, если клики пустые"],
                            ["CR / CPA", "страница и оффер", "лиды и продажи"],
                            ["ROMI / ROAS", "окупаемость", "если сходится атрибуция"],
                            ["ER, saves, shares", "качество органики", "контент без прямой продажи"],
                            ["Frequency", "усталость", "ретаргет, флайты"],
                        ],
                    ),
                    _ul(
                        "Высокий CTR и высокий CPA — люди кликают, лендинг/оффер врёт или трение в форме.",
                        "Низкий CTR и нормальный CPM — проблема сообщения, не «аудитория дорогая».",
                        "ROMI без окна атрибуции и без учёта органики/повторок — самообман.",
                    ),
                    _note(
                        "На Middle ждут связку: гипотеза → метрика этапа → порог «убить/масштабировать». Не словарь аббревиатур."
                    ),
                ],
            ),
            _topic(
                "smm-analytics",
                "Аналитика, UTM, атрибуция",
                "Почему «реклама не работает», а заявка пришла из Direct",
                [
                    _ul(
                        "UTM единообразно: source / medium / campaign / content. Иначе 15 имён одного таргета.",
                        "Пиксель ≠ UTM. Пиксель оптимизирует кабинет, UTM собирает отчёт в GA/Метрике/CRM.",
                        "Last click убивает верх воронки: блог и Reels «не продают», а без них бренд не ищут.",
                        "Сквозная: реклама → заявка → статус в CRM. Без этого SMM спорит с отделом продаж вслепую.",
                        "Промокод / отдельный лендинг / call tracking — когда нельзя доверять кликовой модели.",
                    ),
                    _h("Отчёт, который не стыдно принести"),
                    _ul(
                        "Цель периода, бюджет, что тестировали, победители, провалы, что делаем дальше.",
                        "Не 40 скринов кабинета. 3–5 решений.",
                    ),
                ],
            ),
            _topic(
                "smm-community",
                "Комьюнити и кризисы",
                "Комменты, хейт, блокировки, согласования",
                [
                    _ul(
                        "Скорость ответа — часть продукта. SLA: негатив и «где заказ?» не висят сутки.",
                        "Эскалация: что закрывает SMM, что — поддержка/юрист, что — первый руководитель.",
                        "Кризис: факт → что сделали → что будет дальше. Не спорить в комментариях про «вы сами виноваты».",
                        "Скрыть/бан — инструмент, не стратегия. Публичный разбор один раз, одинаковые правила.",
                        "Согласования: бриф, дедлайн, один ответственный с клиента. Бесконечные правки «сделайте веселее» убивают сроки.",
                    ),
                    _note(
                        "Спросить на собесе сами: «кто утверждает креатив и за сколько часов». Если ответа нет — это риск проекта, его надо назвать."
                    ),
                ],
            ),
        ],
    },
    {
        "id": "analyst",
        "title": "Системный аналитик",
        "topics": [
            _topic(
                "sa-role",
                "Роль системного аналитика",
                "Чем СА не BA и не проджект",
                [
                    _p(
                        "Системный аналитик переводит потребность бизнеса в контракт системы: данные, сценарии, интеграции, ограничения. BA чаще держит бизнес-проблему и процесс. Разработчик реализует. PM держит срок и объём. На практике роли плывут — на собесе важно показать границу ответственности."
                    ),
                    _ul(
                        "Вход: цель, стейкхолдеры, ограничения (закон, легаси, бюджет).",
                        "Выход: согласованные требования, модель данных/API, сценарии, критерии приёмки, открытые вопросы.",
                        "Не выход: «я набросал в Figma и ушёл». Не выход: код вместо спецификации, если вас наняли как СА.",
                        "Middle СА сам ведёт уточнения, видит влияние на смежные системы, не ждёт, пока архитектор разжуёт каждый метод.",
                    ),
                    _note(
                        "Фраза, которая хорошо звучит: «я отвечаю, чтобы разработка поняла что и зачем, а бизнес — что получит и чего не получит»."
                    ),
                ],
            ),
            _topic(
                "sa-requirements",
                "Требования",
                "User story, use case, критерии приёмки, MoSCoW",
                [
                    _h("Формы"),
                    _ul(
                        "User story: как <роль>, хочу <действие>, чтобы <ценность>. Без ценности — это задача, не история.",
                        "Use case: актор, предусловие, основной поток, альтернативы, исключения, постусловие. Сильнее stories, когда сценарий ветвистый.",
                        "Job story: когда <ситуация>, хочу <мотивация>, чтобы <результат> — меньше привязки к роли UI.",
                    ),
                    _h("Критерии приёмки"),
                    _ul(
                        "Given–When–Then. Проверяемо. Без «удобно» и «быстро» без цифры.",
                        "Негатив: пустой ввод, нет прав, таймаут, дубль, частичный сбой интеграции.",
                        "Нефункциональное рядом, не «потом»: SLA, объём, аудит, PII.",
                    ),
                    _code(
                        """
Given пользователь с ролью «оператор»
When он подтверждает заявку с неполным комплектом документов
Then система не меняет статус на «одобрено»
And показывает список недостающих пунктов
And пишет событие в аудит
"""
                    ),
                    _h("Приоритет"),
                    _ul(
                        "MoSCoW: Must / Should / Could / Won't (в этом релизе). Won't важно зафиксировать, иначе scope creep.",
                        "Зависимости и риск: must, без которого интеграция не встанет, важнее «красивой кнопки».",
                    ),
                ],
            ),
            _topic(
                "sa-stakeholders",
                "Стейкхолдеры и сбор",
                "Интервью, конфликт целей, AS-IS",
                [
                    _ul(
                        "Карта стейкхолдеров: кто решает, кто пользуется, кто саботирует, кто платит, кто несёт риск (ИБ, юротдел, бухгалтерия).",
                        "Не собирать требования только у спонсора. Операционист знает обходные Excel, о которых директор не в курсе.",
                        "AS-IS: как есть, с обходами и болью. TO-BE: как будет, с явным «это больше нельзя».",
                        "Конфликт: продажи хотят скорость, риск — контроль. СА не выбирает «кто круче», а выносит развилку на решение с последствиями.",
                        "Артефакт интервью: вопросы, цитаты-факты, открытые пункты. Не «мне показалось, что им нужно».",
                    ),
                    _note(
                        "Красный флаг: «заказчик сам не знает, что хочет, поэтому я придумал систему». Надо сузить проблему и предложить варианты с ценой."
                    ),
                ],
            ),
            _topic(
                "sa-bpmn",
                "Процессы: BPMN и сценарии",
                "Шлюзы, события, кто владеет шагом",
                [
                    _p(
                        "BPMN — общий язык с бизнесом и разработкой. На Middle ждут читать и набросать: дорожки (кто), задачи, XOR/AND, таймер, сообщение, ошибка."
                    ),
                    _ul(
                        "XOR — развилка «или-или». AND — параллельно, потом схождение. Путать их — классика дыр в процессе.",
                        "Каждый шаг: кто исполнитель, какой вход/выход, какая система. «Отдел согласовывает» без роли и срока — не процесс.",
                        "Исключения рисуют, не прячут: отказ, возврат, эскалация, таймаут «молчит 2 дня».",
                        "Activity / sequence UML — когда важнее система и вызовы, чем оргпроцесс. Use case diagram — обзор акторов, не детали.",
                    ),
                    _h("Типичный косяк"),
                    _ul(
                        "Счастливый путь на 8 прямоугольников без отказов. На проде ломается именно отказ.",
                    ),
                ],
            ),
            _topic(
                "sa-data",
                "Данные и интеграции",
                "Сущности, ключи, API, очереди, идемпотентность",
                [
                    _h("Модель"),
                    _ul(
                        "Сущности и связи, ключи, жизненный цикл статуса. Статус — явная машина состояний, не 15 булевых флагов.",
                        "Откуда правда: master-система. Две «главные» карточки клиента — гарантированный рассинхрон.",
                        "SQL на уровне JOIN и группировок: проверить гипотезу по данным, не ждать отчёт от DWH неделю.",
                    ),
                    _h("Интеграции"),
                    _ul(
                        "Синхронный REST: простой запрос-ответ, таймауты, идемпотентность POST, коды ошибок.",
                        "Асинхрон: очередь, outbox, «at least once» → повтор не должен плодить дубли (ключ идемпотентности).",
                        "Контракт: поля, обязательность, примеры, версия. Breaking change — отдельное решение, не «добавим завтра в тот же метод».",
                        "Словарь статусов между системами: ваш «одобрено» ≠ их approved=2.",
                    ),
                    _note(
                        "СА, который говорит «это решит разработка» про дубли платежей и ретраи, выглядит младше. Хотя бы назвать проблему и паттерн."
                    ),
                ],
            ),
            _topic(
                "sa-nfr",
                "Нефункциональные требования",
                "Нагрузка, безопасность, аудит, наблюдаемость",
                [
                    _ul(
                        "Нагрузка: не «чтобы не лагало», а «p95 < 300 мс при 50 rps» или «ночная пачка 200k за 2 часа».",
                        "Доступность: RPO/RTO, если это вообще про ваши данные. Иначе честно: «вне скоупа, хостинг такой-то».",
                        "ИБ: роли, персональные данные, логи без PII, право на забвение, кто видит поле «паспорт».",
                        "Аудит: кто, когда, что изменил. Обязателен в деньгах, доступе, статусах заявок.",
                        "Наблюдаемость: корреляционный id сквозь сервисы, чтобы разбирать «заявка зависла».",
                    ),
                    _p(
                        "NFR, которые нельзя проверить, — пожелания. Либо цифра и сценарий проверки, либо в риски."
                    ),
                ],
            ),
            _topic(
                "sa-delivery",
                "Поставка: трассировка, UAT, изменения",
                "Как требование не потерять по дороге в прод",
                [
                    _ul(
                        "Трассировка: цель → требование → сценарий → тест → релиз. Если баг в проде — видно, какое правило дырявое.",
                        "UAT: реальные роли, реальные данные (обезличенные), не счастливый путь аналитика.",
                        "Change: запрос на изменение, влияние на срок/интеграции, кто утвердил. «Заодно добавим» без оценки — долг.",
                        "Документ живой: устаревшая Confluence хуже короткого актуального OpenAPI + примеры.",
                        "Definition of Ready: можно брать в спринт. Definition of Done: можно выкатывать. СА участвует в обоих.",
                    ),
                    _note(
                        "Middle отличает «я написал ТЗ на 40 страниц» от «команда реально этим пользуется». Второе важнее."
                    ),
                ],
            ),
        ],
    },
]


def topic_count() -> int:
    return sum(len(group["topics"]) for group in GROUPS)
