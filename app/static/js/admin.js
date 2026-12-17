// форма создания черновика.
const form = document.querySelector("#draft-form");
const tokenInput = document.querySelector("#admin-token");
const fileInput = document.querySelector("#quiz-file");
const submitButton = document.querySelector("#create-draft");
const result = document.querySelector("#draft-result");

// элементы карточки текущей сессии.
const sessionCard = document.querySelector("#session-card");
const sessionTitle = document.querySelector("#session-title");
const sessionStatus = document.querySelector("#session-status");
const sessionQuestionCount = document.querySelector("#session-question-count");
const sessionIdElement = document.querySelector("#session-id");
const publishButton = document.querySelector("#publish-session");

// элементы управления токеном регистрации.
const tokenPanel = document.querySelector("#token-panel");
const tokenValue = document.querySelector("#join-token");
const retryButton = document.querySelector("#retry-token");

// элементы управления копированием токена.
const copyButton = document.querySelector("#copy-token");
const copyResult = document.querySelector("#copy-result");


/**
 * Представляет ошибку при выполнении административного HTTP-запроса.
 *
 * Сохраняет сообщение для пользователя и HTTP-статус ответа.
 * Если сервер не вернул ответ, статус принимает значение null.
 *
 * @extends Error
 */
class AdminRequestError extends Error {

    /**
     * Создаёт исключение административного запроса.
     *
     * @param {string} message Описание возникшей ошибки.
     * @param {number|null} [status=null] HTTP-статус ответа сервера.
     *     При отсутствии ответа сервера используется null.
     */
    constructor(message, status = null) {
        // Вызываем конструктор родительского класса Error.
        super(message);
        // Устанавливаем название собственного типа ошибки.
        this.name = "AdminRequestError";
        // Сохраняем HTTP-статус.
        this.status = status;
    }
}

/**
 * Показывает состояние запроса рядом с формой.
 * @param {string} message Текст для администратора.
 * @param {"pending" | "success" | "error"} kind Состояние операции.
 * @returns {void}
 */
function showResult(message, kind) {
    result.dataset.kind = kind;
    result.textContent = message;
}

/**
 * Преобразует описание ошибки FastAPI в текст для администратора.
 *
 * Поддерживает строковые сообщения HTTPException
 * и массивы ошибок валидации Pydantic.
 *
 * Если сервер не предоставил описание ошибки,
 * формирует сообщение на основании HTTP-статуса.
 *
 * @param {number} status HTTP-статус ответа сервера.
 * @param {unknown} detail Значение поля detail из JSON-ответа FastAPI.
 * @returns {string} Подготовленное сообщение для отображения в интерфейсе.
 */
function describeApiError(status, detail) {
    // Обрабатываем строковое сообщение HTTPException.
    if (typeof detail === "string" && detail) {
        return detail;
    }

    // Обрабатываем массив ошибок валидации Pydantic.
    if (Array.isArray(detail) && detail.length > 0) {
        return detail.map(({ loc, msg }) => {
            const field = Array.isArray(loc)
                ? loc.slice(1).join(" → ")
                : "";

            return field ? `${field}: ${msg}` : msg;
        }).join("\n");
    }

    // сообщение подходит для разных операций.
    return `Сервер не смог выполнить запрос (HTTP ${status}).`;
}

/**
 * Выполняет HTTP-запрос к административному API QuizSystem.
 *
 * Формирует заголовок Bearer-авторизации, при необходимости
 * добавляет Content-Type для JSON и отправляет запрос серверу.
 *
 * Поддерживает ответы в виде JSON-объекта и пустые ответы
 * со статусом HTTP 204 No Content.
 *
 * @param {string} path Относительный путь административного API.
 * @param {string} token Токен авторизации администратора.
 * @param {Object} [options={}] Дополнительные параметры запроса.
 * @param {"GET"|"POST"} [options.method="GET"] HTTP-метод запроса.
 * @param {string} [options.body] Тело запроса в формате JSON-строки.
 *
 * @returns {Promise<Record<string, unknown>|null>}
 *     Объект с данными, полученными от сервера,
 *     или null при успешном ответе HTTP 204.
 *
 * @throws {AdminRequestError} Если отсутствует токен администратора,
 *     запрос не удалось отправить, сервер вернул ошибочный HTTP-статус
 *     или успешный ответ содержит некорректные данные.
 */
async function adminRequest(path, token, {method = "GET", body} = {}) {
    // Проверяем наличие административного токена.
    if (!token.trim()) {
        throw new AdminRequestError(
            "Введи токен администратора."
        );
    }

    // Объявляем переменную для ответа сервера.
    let response;

    try {
        // Создаём объект HTTP-заголовков.
        const headers = new Headers();

        // Добавляем токен авторизации администратора.
        headers.set(
            "Authorization",
            `Bearer ${token.trim()}`
        );

        // Указываем формат данных при наличии тела запроса.
        if (body !== undefined) {
            headers.set(
                "Content-Type",
                "application/json"
            );
        }

        // Отправляем HTTP-запрос серверу.
        response = await fetch(path, {
            method,
            headers,
            body,
            mode: "same-origin",
        });

    } catch {
        // Обрабатываем ошибки подготовки и отправки запроса.
        throw new AdminRequestError(
            "Не удалось связаться с сервером."
        );
    }

    // Успешный ответ без содержимого.
    if (response.status === 204) {
        return null;
    }

    // Пытаемся преобразовать ответ сервера в объект JavaScript.
    const data = await response.json().catch(() => null);

    // Обрабатываем ошибочные HTTP-статусы.
    if (!response.ok) {
        throw new AdminRequestError(
            describeApiError(response.status, data?.detail),
            response.status
        );
    }

    // Проверяем структуру успешного ответа сервера.
    if (
        data === null ||
        typeof data !== "object" ||
        Array.isArray(data)
    ) {
        throw new AdminRequestError(
            "Сервер вернул некорректный ответ.",
            response.status
        );
    }

    // Возвращаем полученные данные вызывающей функции.
    return data;
}


/**
 * Создаёт черновик викторины из выбранного JSON-файла.
 *
 * Проверяет заполнение формы, читает содержимое файла,
 * проверяет синтаксис JSON и отправляет данные через adminRequest().
 *
 * После успешного создания черновика сохраняет информацию
 * о сессии и обновляет карточку викторины.
 *
 * Ошибки чтения файла, синтаксиса JSON и административного API
 * обрабатываются внутри функции.
 *
 * @param {SubmitEvent} event Событие отправки формы.
 * @returns {Promise<void>} Завершается после обработки операции
 *     и восстановления доступности кнопки создания черновика.
 */
async function createDraft(event) {
    // Отменяем стандартную отправку HTML-формы.
    event.preventDefault();

    // Предотвращаем повторную отправку запроса.
    if (adminState.isLoading) {
        return;
    }

    // Получаем токен администратора и выбранный файл.
    const token = tokenInput.value.trim();
    const file = fileInput.files?.[0];

    // Проверяем обязательные поля.
    if (!token || !file) {
        showResult(
            "Введи токен администратора и выбери JSON-файл.",
            "error"
        );
        return;
    }

    // Блокируем повторное выполнение операции.
    setLoading(true);

    showResult("Создаём черновик…", "pending");

    try {
        // Читаем содержимое файла.
        const rawJson = await file.text();

        // Проверяем синтаксис JSON.
        const quiz = JSON.parse(rawJson);

        //  используем универсальную функцию запроса.
        const data = await adminRequest(
            "/admin/sessions",
            token,
            {
                method: "POST",
                body: rawJson,
            }
        );

        //  проверяем наличие непустого ID сессии.
        if (
            typeof data?.session_id !== "string" ||
            !data.session_id.trim()
        ) {
            showResult(
                "Сервер вернул ответ без ID сессии.",
                "error"
            );
            return;
        }

        // Сохраняем состояние созданного черновика.
        setDraftState(
            data.session_id,
            quiz.title.trim(),
            quiz.questions.length
        );

        // Уведомляем администратора об успешном создании.
        showResult(
            `Черновик создан. ID сессии: ${data.session_id}`,
            "success"
        );

    } catch (error) {
        // обрабатываем ошибки синтаксиса JSON.
        if (error instanceof SyntaxError) {
            showResult(
                "Файл содержит некорректный JSON.",
                "error"
            );

        // обрабатываем ошибки административного API.
        } else if (error instanceof AdminRequestError) {
            showResult(error.message, "error");

        // обрабатываем непредвиденные ошибки.
        } else {
            console.error(
                "Ошибка создания черновика.",
                error
            );

            showResult(
                "Не удалось прочитать файл или обновить страницу.",
                "error"
            );
        }

    } finally {
        // Восстанавливаем доступность кнопки.
        setLoading(false);
    }
}

/**
 * Состояние административной страницы викторины.
 *
 * @typedef {Object} AdminState
 * @property {string|null} sessionId Идентификатор текущей сессии.
 * @property {string|null} quizTitle Название викторины.
 * @property {number} questionCount Количество вопросов викторины.
 * @property {string|null} joinToken Токен регистрации участников.
 * @property {"empty"|"draft"|"unconfirmed"|"published"|"tokenReady"|"registrationClosed"|"finished"} status
 *    текущее состояние сессии, включая неподтверждённую публикацию.
 * @property {boolean} isLoading Признак выполнения операции.
 */

// начальное состояние административной страницы.

/** @type {AdminState} */
const adminState = {
    sessionId: null,
    quizTitle: null,
    questionCount: 0,
    joinToken: null,
    status: "empty",
    isLoading: false,
};

/**
 * Сохраняет информацию об успешно созданном черновике
 * и обновляет карточку текущей сессии.
 *
 * При создании нового черновика сбрасывает токен регистрации
 * предыдущей сессии и устанавливает статус draft.
 *
 * @param {string} sessionId Идентификатор созданной сессии.
 * @param {string} quizTitle Название викторины.
 * @param {number} questionCount Количество вопросов.
 * @returns {void} Обновляет состояние страницы и карточку сессии.
 * @throws {TypeError} Если при отображении карточки отсутствуют
 *     обязательные HTML-элементы.
 */
function setDraftState(sessionId, quizTitle, questionCount) {
    adminState.sessionId = sessionId;
    adminState.quizTitle = quizTitle;
    adminState.questionCount = questionCount;
    adminState.joinToken = null;
    adminState.status = "draft";

    // отображаем обновлённое состояние сессии.
    renderSession();
}

// управление состоянием загрузки всей страницы.

/**
 * Устанавливает состояние выполнения административной операции.
 *
 * Во время выполнения запроса блокирует создание нового
 * черновика и публикацию текущей викторины.
 *
 * После завершения операции обновляет доступность кнопок
 * с учётом текущего состояния сессии.
 *
 * @param {boolean} isLoading Признак выполнения операции.
 *     true — операция выполняется.
 *     false — операция завершена.
 *
 * @returns {void} Обновляет состояние страницы
 *     и доступность элементов управления.
 *
 * @throws {TypeError} Если обязательные элементы управления
 *     отсутствуют в DOM документа.
 */
function setLoading(isLoading) {
    // Сохраняем состояние загрузки.
    adminState.isLoading = isLoading;
    // Управляем кнопкой создания черновика.
    submitButton.disabled = isLoading;
    //  обновляем карточку и кнопку публикации.
    renderSession();
}

// отображаемые названия состояний сессии.

/**
 * Сопоставляет внутренние состояния административной страницы
 * с названиями статусов, отображаемыми пользователю.
 *
 * @type {Readonly<Record<AdminState["status"], string>>}
 */
const SESSION_STATUS_LABELS = Object.freeze({
    empty: "Сессия отсутствует",
    draft: "Черновик",
    // сервер мог выполнить публикацию без получения ответа клиентом.
    unconfirmed: "Публикация не подтверждена",
    published: "Опубликована",
    // получение токена подтверждает его доступность.
    tokenReady: "Токен получен",
    registrationClosed: "Регистрация закрыта",
    finished: "Завершена"
});

// управление карточкой и копированием токена.

/**
 * Обновляет карточку текущей сессии викторины.
 *
 * Управляет отображением информации о викторине,
 * доступностью публикации, получением и копированием
 * токена регистрации.
 *
 * При переходе в состояние без доступного токена
 * очищает значение предыдущего токена и сообщение
 * о результате его копирования.
 *
 * @returns {void} Обновляет HTML-элементы страницы.
 *
 * @throws {TypeError} Если обязательные HTML-элементы
 *     отсутствуют в DOM документа.
 */
function renderSession() {
    // Проверяем наличие текущей сессии.
    const hasSession = adminState.sessionId !== null;

    // Управляем видимостью карточки.
    sessionCard.hidden = !hasSession;

    // Определяем доступность кнопки публикации.
    publishButton.disabled =
        !hasSession ||
        adminState.status !== "draft" ||
        adminState.isLoading;

    // Проверяем состояние токена.
    const ready = adminState.status === "tokenReady";

    // Управляем видимостью панели токена.
    tokenPanel.hidden = !ready;

    // определяем доступность кнопки копирования.
    copyButton.disabled =
        !ready ||
        !adminState.joinToken ||
        adminState.isLoading;

    //очищаем предыдущий результат копирования.
    if (!ready) {
        copyResult.textContent = "";

        // Удаляем атрибут оформления сообщения.
        delete copyResult.dataset.kind;
    }

    // Отображаем токен или очищаем его значение.
    tokenValue.textContent = ready
        ? adminState.joinToken
        : "";

    // Управляем видимостью кнопки повторного получения токена.
    retryButton.hidden = ![
        "published",
        "unconfirmed",
    ].includes(adminState.status);

    // Блокируем кнопку повторного получения во время загрузки.
    retryButton.disabled = adminState.isLoading;

    // При отсутствии сессии прекращаем выполнение.
    if (!hasSession) {
        return;
    }

    // Отображаем название викторины.
    sessionTitle.textContent = adminState.quizTitle ?? "";

    // Отображаем количество вопросов.
    sessionQuestionCount.textContent = String(
        adminState.questionCount
    );

    // Отображаем идентификатор сессии.
    sessionIdElement.textContent = adminState.sessionId;

    // Отображаем текущий статус.
    sessionStatus.textContent =
        SESSION_STATUS_LABELS[adminState.status];

    // Обновляем CSS-оформление статуса.
    sessionStatus.dataset.status = adminState.status;
}

// получение токена регистрации через FastAPI.

/**
 * Запрашивает токен регистрации участников для указанной сессии.
 *
 * Выполняет авторизованный GET-запрос к административному API
 * и проверяет наличие непустого строкового поля join_token
 * в полученном JSON-ответе.
 *
 * Самостоятельно не изменяет состояние страницы и HTML-элементы.
 *
 * @param {string} sessionId Идентификатор опубликованной сессии.
 * @param {string} token Токен авторизации администратора.
 *
 * @returns {Promise<string>} Токен регистрации участников.
 *
 * @throws {AdminRequestError} Если сервер отклонил запрос,
 *     произошла сетевая ошибка, токен недоступен или ответ
 *     не содержит корректного поля join_token.
 */
async function getJoinToken(sessionId, token) {
    // Формируем адрес получения токена.
    const path = `/admin/sessions/${encodeURIComponent(sessionId)}/join-token`;
    // Выполняем GET-запрос через существующую функцию.
    const data = await adminRequest(path, token);
    // Проверяем наличие корректного токена в ответе сервера.
    if (
        typeof data?.join_token !== "string" ||
        !data.join_token.trim()
    ) {
        throw new AdminRequestError(
            "Сервер не вернул токен регистрации."
        );
    }

    // Возвращаем проверенное значение.
    return data.join_token.trim();
}

// получение токена и обновление состояния страницы.

/**
 * Получает токен регистрации текущей сессии и отображает его
 * в административном интерфейсе.
 *
 * Выполняется после публикации или при повторном запросе
 * токена администратором.
 *
 * Предотвращает параллельное выполнение операций.
 * При успешном получении сохраняет токен в adminState
 * и устанавливает состояние tokenReady.
 *
 * Если публикация ранее не была подтверждена и сервер
 * возвращает 404, восстанавливает возможность публикации
 * с предупреждением для администратора.
 *
 * @param {boolean} [justPublished=false] Признак вызова сразу
 *     после подтверждённой успешной публикации викторины.
 *
 * @returns {Promise<void>} Завершается после получения токена
 *     или обработки ошибки и обновления интерфейса.
 */
async function loadJoinToken(justPublished = false) {
    // Получаем текущее состояние сессии.
    const { sessionId, status, isLoading } = adminState;

    // Проверяем возможность получения токена.
    if (
        isLoading ||
        !sessionId ||
        (status !== "published" && status !== "unconfirmed")
    ) {
        return;
    }

    // Получаем актуальный токен администратора.
    const token = tokenInput.value.trim();

    // Проверяем наличие административного токена.
    if (!token) {
        showResult(
            "Введи токен администратора.",
            "error"
        );

        tokenInput.focus();
        return;
    }

    // Блокируем повторные запросы.
    setLoading(true);

    // Уведомляем администратора о начале операции.
    showResult(
        "Получаем токен регистрации…",
        "pending"
    );

    try {
        // Получаем токен через административный API.
        adminState.joinToken = await getJoinToken(
            sessionId,
            token
        );

        // Обновляем состояние страницы.
        adminState.status = "tokenReady";

        // Формируем сообщение в зависимости от сценария.
        showResult(
            justPublished
                ? "Викторина опубликована. Регистрация открыта."
                : "Токен регистрации получен.",
            "success"
        );

    } catch (error) {
        // Обрабатываем отсутствие токена после
        // неподтверждённой публикации.
        if (
            status === "unconfirmed" &&
            error instanceof AdminRequestError &&
            error.status === 404
        ) {
            // Разрешаем вручную повторить публикацию.
            adminState.status = "draft";

            showResult(
                "Токен недоступен. Проверь сессию перед повторной публикацией.",
                "error"
            );

            return;
        }

        // Получаем описание ошибки API.
        const detail = error instanceof AdminRequestError
            ? error.message
            : "Ошибка получения токена.";

        // Сохраняем информацию о результате публикации.
        const prefix = status === "published"
            ? "Викторина опубликована."
            : "Публикация не подтверждена.";

        // Выводим сообщение администратору.
        showResult(
            `${prefix} ${detail}`,
            "error"
        );

    } finally {
        // Восстанавливаем доступность элементов управления.
        setLoading(false);
    }
}


// публикация с автоматическим получением токена.

/**
 * Публикует текущий черновик викторины и инициирует
 * получение токена регистрации участников.
 *
 * После успешного ответа HTTP 204 переводит сессию
 * в состояние published.
 *
 * Если результат публикации неизвестен или сервер сообщил
 * о конфликте HTTP 409, пытается проверить доступность
 * токена без повторной отправки POST-запроса.
 *
 * Ошибки авторизации и другие ошибки API обрабатываются
 * внутри функции.
 *
 * @returns {Promise<void>} Завершается после публикации
 *     и попытки получения токена регистрации.
 */
async function publishSession() {
    // Получаем необходимые свойства состояния.
    const { sessionId, status, isLoading } = adminState;

    // Проверяем возможность публикации.
    if (isLoading || status !== "draft" || !sessionId) {
        return;
    }

    // Получаем токен администратора.
    const token = tokenInput.value.trim();

    // Проверяем наличие токена.
    if (!token) {
        showResult(
            "Введи токен администратора.",
            "error"
        );

        tokenInput.focus();
        return;
    }

    // Блокируем повторную отправку.
    setLoading(true);

    showResult(
        "Публикуем викторину…",
        "pending"
    );

    try {
        // Отправляем запрос публикации.
        const data = await adminRequest(
            `/admin/sessions/${encodeURIComponent(sessionId)}/publish`,
            token,
            {
                method: "POST",
            }
        );

        // различаем подтверждённую публикацию
        // и неожиданный успешный ответ сервера.
        adminState.status = data === null
            ? "published"
            : "unconfirmed";

    } catch (error) {
        //  проверяем ситуации, при которых
        // публикация могла быть выполнена ранее.
        if (
            error instanceof AdminRequestError &&
            (
                error.status === null ||
                error.status === 409 ||
                (
                    error.status >= 200 &&
                    error.status < 300
                )
            )
        ) {
            // Проверим доступность токена после завершения запроса.
            adminState.status = "unconfirmed";

        } else {
            // Обрабатываем остальные ошибки.
            showResult(
                error instanceof AdminRequestError
                    ? error.message
                    : "Ошибка публикации викторины.",
                "error"
            );

            return;
        }

    } finally {
        // Завершаем операцию публикации.
        setLoading(false);
    }

    // автоматически запрашиваем токен регистрации.
    await loadJoinToken(
        adminState.status === "published"
    );
}

// копирование токена регистрации в буфер обмена.

/**
 * Копирует токен регистрации текущей викторины
 * в системный буфер обмена через Clipboard API.
 *
 * Проверяет наличие токена и состояние сессии.
 * Предотвращает повторное выполнение операции во время загрузки.
 *
 * Если Clipboard API отсутствует или браузер отклонил запрос,
 * выделяет токен в документе и предлагает ручное копирование.
 *
 * Перед отображением результата проверяет, что текущая сессия
 * и её токен не изменились за время асинхронной операции.
 *
 * Функция не отправляет HTTP-запросы и не изменяет данные
 * викторины на сервере.
 *
 * @returns {Promise<void>} Завершается после попытки копирования
 *     и отображения результата в интерфейсе.
 *
 * @throws {TypeError} Если обязательные HTML-элементы
 *     отсутствуют в DOM документа.
 *
 * Ошибки доступа к буферу обмена обрабатываются внутри функции.
 */
async function copyJoinToken() {
    // Получаем состояние сессии на момент нажатия кнопки.
    const {
        sessionId,
        status,
        joinToken,
        isLoading,
    } = adminState;

    // Проверяем возможность копирования.
    if (
        isLoading ||
        status !== "tokenReady" ||
        !joinToken
    ) {
        return;
    }

    // Блокируем повторное выполнение операции.
    setLoading(true);

    // Сообщаем о начале копирования.
    copyResult.textContent = "Копируем токен…";
    copyResult.dataset.kind = "pending";

    // Сохраняем результат выполнения операции.
    let copied = false;

    try {
        // Проверяем доступность метода записи в буфер обмена.
        if (typeof navigator.clipboard?.writeText === "function") {

            // Записываем токен регистрации в буфер обмена.
            await navigator.clipboard.writeText(joinToken);

            // Подтверждаем успешное завершение записи.
            copied = true;
        }

    } catch {
        // Браузер мог запретить доступ к буферу обмена.
        copied = false;

    } finally {
        // Восстанавливаем доступность элементов управления.
        setLoading(false);
    }

    // Проверяем, что за время копирования сессия не изменилась.
    if (
        adminState.sessionId !== sessionId ||
        adminState.joinToken !== joinToken ||
        adminState.status !== "tokenReady"
    ) {
        return;
    }

    // Отображаем подтверждение успешного копирования.
    if (copied) {
        copyResult.dataset.kind = "success";
        copyResult.textContent = "Токен скопирован.";

        return;
    }

    // Предлагаем ручное копирование при недоступности Clipboard API.
    copyResult.dataset.kind = "manual";

    copyResult.textContent =
        "Скопируйте токен вручную через меню браузера " +
        "или Ctrl+C (на Mac — ⌘C).";

    // Автоматически выделяем текст токена.
    window.getSelection()?.selectAllChildren(tokenValue);
}


// Регистрация обработчика создания черновика.
form.addEventListener("submit", createDraft);
// Регистрация обработчика публикации.
publishButton.addEventListener("click", publishSession);
// Регистрация обработчика повторного получения токена.
retryButton.addEventListener(
    "click",
    () => loadJoinToken()
);
// регистрация обработчика копирования токена.
copyButton.addEventListener("click", copyJoinToken);
// Первоначальное отображение состояния страницы.
renderSession();
// Активируем кнопку создания черновика.
submitButton.disabled = false;