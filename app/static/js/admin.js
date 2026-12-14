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
 * Преобразует ответ FastAPI в текст для формы.
 * @param {number} status HTTP-статус ответа.
 * @param {unknown} detail Поле detail из JSON-ответа.
 * @returns {string} Сообщение для администратора.
 */
function describeApiError(status, detail) {
    if (typeof detail === "string" && detail) {
        return detail;
    }

    if (Array.isArray(detail) && detail.length > 0) {
        return detail.map(({ loc, msg }) => {
            const field = Array.isArray(loc) ? loc.slice(1).join(" → ") : "";
            return field ? `${field}: ${msg}` : msg;
        }).join("\n");
    }

    return `Сервер не смог создать черновик (HTTP ${status}).`;
}

/**
 * Создаёт черновик викторины из выбранного JSON-файла.
 *
 * Проверяет наличие административного токена и файла,
 * читает содержимое файла, проверяет синтаксис JSON
 * и отправляет данные на сервер.
 *
 * После успешного создания черновика сохраняет информацию
 * о сессии в состоянии административной страницы.
 *
 * @param {SubmitEvent} event Событие отправки формы.
 * @returns {Promise<void>} Завершается после обработки запроса
 *     и обновления состояния интерфейса.
 *
 * @throws {SyntaxError} При некорректном синтаксисе JSON.
 *     Исключение обрабатывается внутри функции.
 * @throws {TypeError} При сетевой ошибке запроса fetch.
 *     Исключение обрабатывается внутри функции.
 */
async function createDraft(event) {
    event.preventDefault();

    // проверяем состояние выполняемой операции.
    if (adminState.isLoading) {
        return;
    }

    const token = tokenInput.value.trim();
    const file = fileInput.files?.[0];

    if (!token || !file) {
        showResult(
            "Введи токен администратора и выбери JSON-файл.",
            "error"
        );
        return;
    }

    // включаем состояние загрузки.
    setLoading(true);

    showResult("Создаём черновик…", "pending");

    try {
        const rawJson = await file.text();

        // сохраняем результат преобразования JSON.
        const quiz = JSON.parse(rawJson);

        const response = await fetch("/admin/sessions", {
            method: "POST",
            headers: {
                "Authorization": `Bearer ${token}`,
                "Content-Type": "application/json",
            },
            body: rawJson,
        });

        const data = await response.json().catch(() => null);

        if (!response.ok) {
            showResult(
                describeApiError(response.status, data?.detail),
                "error"
            );
            return;
        }

        if (typeof data?.session_id !== "string" || !data.session_id) {
            showResult(
                "Сервер вернул ответ без ID сессии.",
                "error"
            );
            return;
        }

        // сохраняем состояние после успешной проверки сервером.
        setDraftState(
            data.session_id,
            quiz.title.trim(),
            quiz.questions.length
        );

        showResult(
            `Черновик создан. ID сессии: ${data.session_id}`,
            "success"
        );

    } catch (error) {
        const message = error instanceof SyntaxError
            ? "Файл содержит некорректный JSON."
            : "Не удалось прочитать файл или связаться с сервером.";

        showResult(message, "error");

    } finally {
        // снимаем состояние загрузки при любом результате.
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

// централизованное управление состоянием загрузки.

/**
 * Изменяет состояние загрузки административной страницы.
 *
 * Блокирует кнопку создания черновика на время выполнения
 * операции и восстанавливает её доступность после завершения.
 * Предотвращает повторную отправку формы во время обработки.
 *
 * @param {boolean} isLoading Признак выполнения операции.
 *     true — операция выполняется.
 *     false — операция завершена.
 * @returns {void} Изменяет состояние страницы и доступность кнопки.
 */
function setLoading(isLoading) {
    adminState.isLoading = isLoading;
    submitButton.disabled = isLoading;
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

// отображение текущего состояния сессии.

/**
 * Обновляет карточку викторины на основании текущего состояния
 * административной страницы.
 *
 * При отсутствии сессии скрывает карточку.
 * При наличии сессии отображает название викторины,
 * количество вопросов, идентификатор и текущий статус.
 *
 * Текстовые данные устанавливаются через textContent,
 * чтобы содержимое загруженного файла отображалось как текст.
 *
 * Функция использует объект adminState и ссылки на элементы DOM.
 * Сетевые запросы не выполняет.
 *
 * @returns {void} Обновляет HTML-элементы административной страницы.
 * @throws {TypeError} Если обязательные элементы карточки
 *     отсутствуют в HTML-разметке.
 */
function renderSession() {    
    const hasSession = adminState.sessionId !== null;    
    sessionCard.hidden = !hasSession;   
    if (!hasSession) {
        return;
    }
    
    sessionTitle.textContent = adminState.quizTitle ?? "";    
    sessionQuestionCount.textContent = String(adminState.questionCount);   
    sessionIdElement.textContent = adminState.sessionId;    
    sessionStatus.textContent = SESSION_STATUS_LABELS[adminState.status];    
    sessionStatus.dataset.status = adminState.status;    
    publishButton.disabled = true;
}

form.addEventListener("submit", createDraft);
renderSession();
submitButton.disabled = false;