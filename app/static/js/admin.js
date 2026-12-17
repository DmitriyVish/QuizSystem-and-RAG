//  форма создания черновика.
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
 * @property {"empty"|"draft"|"published"|"tokenReady"|"registrationClosed"|"finished"} status
 *     Текущее состояние сессии в интерфейсе.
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
    published: "Опубликована",
    tokenReady: "Регистрация открыта",
    registrationClosed: "Регистрация закрыта",
    finished: "Завершена",
});

// управление карточкой и доступностью публикации.

/**
 * Обновляет карточку текущей сессии викторины.
 *
 * Отображает название викторины, количество вопросов,
 * идентификатор сессии и её текущий статус.
 *
 * Разрешает публикацию только при наличии черновика
 * и отсутствии выполняющихся операций.
 *
 * При отсутствии сессии скрывает карточку.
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
    // определяем доступность кнопки публикации.
    publishButton.disabled =
        !hasSession ||
        adminState.status !== "draft" ||
        adminState.isLoading;

    // При отсутствии сессии прекращаем выполнение функции.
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
    // Отображаем название текущего статуса.
    sessionStatus.textContent =
        SESSION_STATUS_LABELS[adminState.status];
    // Обновляем CSS-оформление статуса.
    sessionStatus.dataset.status = adminState.status;  
}

// публикация текущего черновика викторины.

/**
 * Публикует текущий черновик викторины через административный API.
 *
 * Проверяет наличие сессии, её текущий статус и токен
 * администратора. Предотвращает повторную отправку запроса
 * во время выполнения другой операции.
 *
 * Отправляет POST-запрос на публикацию викторины.
 * После получения HTTP 204 No Content переводит интерфейс
 * в состояние published.
 *
 * Ошибки авторизации, сетевые ошибки и ошибки API
 * обрабатываются внутри функции.
 *
 * @returns {Promise<void>} Завершается после обработки
 *     результата публикации и обновления интерфейса.
 */
async function publishSession() {
    // Получаем необходимые свойства текущего состояния.
    const { sessionId, status, isLoading } = adminState;

    // Проверяем возможность публикации.
    if (isLoading || status !== "draft" || !sessionId) {
        return;
    }

    // Получаем актуальный токен администратора.
    const token = tokenInput.value.trim();

    // Проверяем наличие токена.
    if (!token) {
        showResult(
            "Введи токен администратора.",
            "error"
        );

        // Перемещаем курсор в поле ввода токена.
        tokenInput.focus();

        return;
    }

    // Блокируем повторное выполнение операции.
    setLoading(true);

    // Уведомляем администратора о начале публикации.
    showResult(
        "Публикуем викторину…",
        "pending"
    );

    try {
        // Отправляем запрос на публикацию текущей сессии.
        const data = await adminRequest(
            `/admin/sessions/${encodeURIComponent(sessionId)}/publish`,
            token,
            {
                method: "POST",
            }
        );

        // Ожидаем HTTP 204, который adminRequest преобразует в null.
        if (data !== null) {
            showResult(
                "Неожиданный ответ сервера. Публикация не подтверждена.",
                "error"
            );

            return;
        }

        // Изменяем состояние после подтверждения публикации.
        adminState.status = "published";

        // Отображаем сообщение об успешной операции.
        showResult(
            "Викторина опубликована. Регистрация открыта.",
            "success"
        );

    } catch (error) {
        // Обрабатываем ошибки административного API.
        if (error instanceof AdminRequestError) {

            // При отсутствии ответа результат публикации неизвестен.
            const message = error.status === null
                ? "Ответ сервера не получен. Публикация не подтверждена."
                : error.message;

            showResult(message, "error");

        } else {
            // Регистрируем непредвиденную ошибку в консоли.
            console.error(
                "Ошибка публикации викторины.",
                error
            );

            showResult(
                "Не удалось подтвердить публикацию.",
                "error"
            );
        }

    } finally {
        // Снимаем блокировку и обновляем карточку сессии.
        setLoading(false);
    }
}

// Регистрация обработчика создания черновика.
form.addEventListener("submit", createDraft);
// регистрация обработчика публикации викторины.
publishButton.addEventListener("click", publishSession);
// Первоначальное отображение состояния страницы.
renderSession();
// Активируем кнопку создания черновика.
submitButton.disabled = false;