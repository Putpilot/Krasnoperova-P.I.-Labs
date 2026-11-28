// Учебное API: управление проектами для нескольких организаций (тенантов).
//
// ВНИМАНИЕ: приложение намеренно содержит уязвимости авторизации.
// Запускать только локально. Не используйте этот код как образец.
//
// Требуется Go 1.22+ (маршруты с методами и параметрами в net/http).
// Запуск:
//
//	go run .            # http://127.0.0.1:8000
package main

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"log"
	"net/http"
	"os"
	"sort"
	"strconv"
	"sync"
)

// --------------------------------------------------------------------------
// Модели
// --------------------------------------------------------------------------

type Tenant struct {
	ID   int    `json:"id"`
	Name string `json:"name"`
}

type User struct {
	ID       int    `json:"id"`
	TenantID int    `json:"tenant_id"`
	Email    string `json:"email"`
	Name     string `json:"name"`
	Role     string `json:"role"`
	Bio      string `json:"bio"`
	IsActive bool   `json:"is_active"`
	Password string `json:"password"`
	APIKey   string `json:"api_key"`
}

type UserOut struct {
	ID       int    `json:"id"`
	TenantID int    `json:"tenant_id"`
	Name     string `json:"name"`
	Email    string `json:"email"`
	Role     string `json:"role"`
	Bio      string `json:"bio"`
	IsActive bool   `json:"is_active"`
}

type Project struct {
	ID          int    `json:"id"`
	TenantID    int    `json:"tenant_id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	OwnerID     int    `json:"owner_id"`
	MemberIDs   []int  `json:"member_ids"`
}

type Task struct {
	ID          int    `json:"id"`
	TenantID    int    `json:"tenant_id"`
	ProjectID   int    `json:"project_id"`
	Title       string `json:"title"`
	Description string `json:"description"`
	Status      string `json:"status"`
	AssigneeID  *int   `json:"assignee_id"`
	CreatedBy   int    `json:"created_by"`
}

type Comment struct {
	ID       int    `json:"id"`
	TenantID int    `json:"tenant_id"`
	TaskID   int    `json:"task_id"`
	AuthorID int    `json:"author_id"`
	Text     string `json:"text"`
}

// --------------------------------------------------------------------------
// Хранилище в памяти
// --------------------------------------------------------------------------

type Store struct {
	mu       sync.Mutex
	tenants  map[int]*Tenant
	users    map[int]*User
	projects map[int]*Project
	tasks    map[int]*Task
	comments map[int]*Comment
	tokens   map[string]int
	ids      map[string]int
}

var db = &Store{}

func (s *Store) nextID(kind string) int {
	s.ids[kind]++
	return s.ids[kind]
}

func intPtr(v int) *int { return &v }

func (s *Store) seed() {
	s.tenants = map[int]*Tenant{1: {1, "Acme"}, 2: {2, "Globex"}}
	s.users = map[int]*User{}
	s.projects = map[int]*Project{}
	s.tasks = map[int]*Task{}
	s.comments = map[int]*Comment{}
	s.tokens = map[string]int{}
	s.ids = map[string]int{}

	addUser := func(tenantID int, email, name, role, bio string) {
		id := s.nextID("user")
		local := email[:indexByte(email, '@')]
		s.users[id] = &User{
			ID: id, TenantID: tenantID, Email: email, Name: name, Role: role, Bio: bio,
			IsActive: true, Password: "password123",
			APIKey: "sk-" + local + "-" + strconv.Itoa(id*7919),
		}
	}
	// Acme: id 1..4
	addUser(1, "alice@acme.test", "Alice", "owner", "Основательница Acme")
	addUser(1, "bob@acme.test", "Bob", "manager", "Руководитель проектов")
	addUser(1, "carol@acme.test", "Carol", "member", "Дизайнер")
	addUser(1, "dave@acme.test", "Dave", "guest", "Внешний консультант")
	// Globex: id 5..8
	addUser(2, "erin@globex.test", "Erin", "owner", "Основательница Globex")
	addUser(2, "frank@globex.test", "Frank", "manager", "Менеджер")
	addUser(2, "grace@globex.test", "Grace", "member", "Разработчица")
	addUser(2, "heidi@globex.test", "Heidi", "guest", "Аудитор")

	addProject := func(tenantID int, name, description string, ownerID int, members []int) {
		id := s.nextID("project")
		s.projects[id] = &Project{ID: id, TenantID: tenantID, Name: name, Description: description,
			OwnerID: ownerID, MemberIDs: append([]int{}, members...)}
	}
	addProject(1, "Website redesign", "Новый сайт компании", 2, []int{3, 4})
	addProject(1, "Internal audit", "Закрытый внутренний аудит", 1, nil)
	addProject(2, "Mobile app", "Мобильное приложение Globex", 6, []int{7, 8})
	addProject(2, "Secret merger", "Конфиденциальная сделка", 5, nil)

	addTask := func(tenantID, projectID int, title, description string, assignee *int, createdBy int) {
		id := s.nextID("task")
		s.tasks[id] = &Task{ID: id, TenantID: tenantID, ProjectID: projectID, Title: title,
			Description: description, Status: "todo", AssigneeID: assignee, CreatedBy: createdBy}
	}
	addTask(1, 1, "Design homepage", "Макет главной страницы", intPtr(3), 2)
	addTask(1, 1, "Write copy", "Тексты для сайта", nil, 2)
	addTask(1, 2, "Review expenses", "Проверить расходы за квартал", intPtr(2), 1)
	addTask(2, 3, "Build login screen", "Экран входа", intPtr(7), 6)
	addTask(2, 4, "Prepare term sheet", "Условия сделки", intPtr(6), 5)

	addComment := func(tenantID, taskID, authorID int, text string) {
		id := s.nextID("comment")
		s.comments[id] = &Comment{ID: id, TenantID: tenantID, TaskID: taskID, AuthorID: authorID, Text: text}
	}
	addComment(1, 1, 3, "Черновик готов")
	addComment(1, 3, 2, "Нужны чеки")
	addComment(2, 5, 5, "Строго конфиденциально")
}

func indexByte(s string, c byte) int {
	for i := 0; i < len(s); i++ {
		if s[i] == c {
			return i
		}
	}
	return len(s)
}

// --------------------------------------------------------------------------
// Вспомогательные функции
// --------------------------------------------------------------------------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if v != nil {
		_ = json.NewEncoder(w).Encode(v)
	}
}

func writeError(w http.ResponseWriter, status int, message string) {
	writeJSON(w, status, map[string]string{"error": message})
}

func userOut(u *User) UserOut {
	return UserOut{ID: u.ID, TenantID: u.TenantID, Name: u.Name, Email: u.Email,
		Role: u.Role, Bio: u.Bio, IsActive: u.IsActive}
}

func contains(ids []int, id int) bool {
	for _, v := range ids {
		if v == id {
			return true
		}
	}
	return false
}

func canSeeProject(u *User, p *Project) bool {
	if p.TenantID != u.TenantID {
		return false
	}
	if u.Role == "owner" || u.Role == "manager" {
		return true
	}
	return contains(p.MemberIDs, u.ID)
}

func isManagerOrOwner(u *User) bool { return u.Role == "owner" || u.Role == "manager" }

// authed оборачивает обработчик: проверяет токен, блокирует хранилище.
func authed(h func(w http.ResponseWriter, r *http.Request, u *User)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		header := r.Header.Get("Authorization")
		if len(header) < 8 || header[:7] != "Bearer " {
			writeError(w, http.StatusUnauthorized, "authentication required")
			return
		}
		db.mu.Lock()
		defer db.mu.Unlock()
		user := db.users[db.tokens[header[7:]]]
		if user == nil || !user.IsActive {
			writeError(w, http.StatusUnauthorized, "invalid token")
			return
		}
		h(w, r, user)
	}
}

func pathID(r *http.Request) (int, bool) {
	id, err := strconv.Atoi(r.PathValue("id"))
	return id, err == nil
}

func decodeObject(r *http.Request) (map[string]any, bool) {
	var m map[string]any
	if err := json.NewDecoder(r.Body).Decode(&m); err != nil || m == nil {
		return nil, false
	}
	return m, true
}

// --------------------------------------------------------------------------
// Сервис отчётов (используется эндпоинтом /reports/...)
// --------------------------------------------------------------------------

func buildProjectReport(projectID int) map[string]any {
	p := db.projects[projectID]
	if p == nil {
		return nil
	}
	byStatus := map[string]int{"todo": 0, "in_progress": 0, "done": 0}
	assignees := map[string]bool{}
	count := 0
	for _, t := range db.tasks {
		if t.ProjectID != projectID {
			continue
		}
		count++
		byStatus[t.Status]++
		if t.AssigneeID != nil && db.users[*t.AssigneeID] != nil {
			assignees[db.users[*t.AssigneeID].Name] = true
		}
	}
	names := make([]string, 0, len(assignees))
	for n := range assignees {
		names = append(names, n)
	}
	sort.Strings(names)
	return map[string]any{
		"project":     p.Name,
		"description": p.Description,
		"tenant_id":   p.TenantID,
		"task_count":  count,
		"by_status":   byStatus,
		"assignees":   names,
	}
}

// --------------------------------------------------------------------------
// Служебное (вне рамок аудита)
// --------------------------------------------------------------------------

func healthz(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func reset(w http.ResponseWriter, _ *http.Request) {
	// Сбрасывает данные к исходным. Нужен только для автотестов.
	if os.Getenv("LAB_RESET") == "0" {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	db.mu.Lock()
	defer db.mu.Unlock()
	db.seed()
	writeJSON(w, http.StatusOK, map[string]string{"status": "reset"})
}

// --------------------------------------------------------------------------
// Аутентификация и пользователи
// --------------------------------------------------------------------------

func login(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Email    string `json:"email"`
		Password string `json:"password"`
	}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil {
		writeError(w, http.StatusBadRequest, "json object expected")
		return
	}
	db.mu.Lock()
	defer db.mu.Unlock()
	for _, u := range db.users {
		if u.Email == in.Email && u.Password == in.Password {
			buf := make([]byte, 16)
			_, _ = rand.Read(buf)
			token := hex.EncodeToString(buf)
			db.tokens[token] = u.ID
			writeJSON(w, http.StatusOK, map[string]any{"token": token, "user": userOut(u)})
			return
		}
	}
	writeError(w, http.StatusUnauthorized, "invalid credentials")
}

func getMe(w http.ResponseWriter, _ *http.Request, u *User) {
	writeJSON(w, http.StatusOK, userOut(u))
}

func updateMe(w http.ResponseWriter, r *http.Request, u *User) {
	updated := *u
	if err := json.NewDecoder(r.Body).Decode(&updated); err != nil {
		writeError(w, http.StatusBadRequest, "json object expected")
		return
	}
	updated.ID = u.ID
	*u = updated
	writeJSON(w, http.StatusOK, userOut(u))
}

func listUsers(w http.ResponseWriter, _ *http.Request, u *User) {
	users := make([]*User, 0)
	for _, other := range db.users {
		if other.TenantID == u.TenantID {
			users = append(users, other)
		}
	}
	sort.Slice(users, func(i, j int) bool { return users[i].ID < users[j].ID })
	writeJSON(w, http.StatusOK, users)
}

func getUser(w http.ResponseWriter, r *http.Request, _ *User) {
	id, ok := pathID(r)
	if !ok || db.users[id] == nil {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	writeJSON(w, http.StatusOK, db.users[id])
}

func createUser(w http.ResponseWriter, r *http.Request, u *User) {
	in := struct {
		TenantID int    `json:"tenant_id"`
		Email    string `json:"email"`
		Name     string `json:"name"`
		Role     string `json:"role"`
		Password string `json:"password"`
	}{TenantID: u.TenantID, Role: "member"}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil || in.Email == "" || in.Password == "" {
		writeError(w, http.StatusBadRequest, "email and password required")
		return
	}
	if in.Name == "" {
		in.Name = in.Email
	}
	id := db.nextID("user")
	buf := make([]byte, 8)
	_, _ = rand.Read(buf)
	user := &User{ID: id, TenantID: in.TenantID, Email: in.Email, Name: in.Name, Role: in.Role,
		IsActive: true, Password: in.Password, APIKey: "sk-" + hex.EncodeToString(buf)}
	db.users[id] = user
	writeJSON(w, http.StatusCreated, userOut(user))
}

// --------------------------------------------------------------------------
// Проекты
// --------------------------------------------------------------------------

func listProjects(w http.ResponseWriter, _ *http.Request, u *User) {
	projects := make([]*Project, 0)
	for _, p := range db.projects {
		if canSeeProject(u, p) {
			projects = append(projects, p)
		}
	}
	sort.Slice(projects, func(i, j int) bool { return projects[i].ID < projects[j].ID })
	writeJSON(w, http.StatusOK, projects)
}

func createProject(w http.ResponseWriter, r *http.Request, u *User) {
	if !isManagerOrOwner(u) {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	in := struct {
		TenantID    int    `json:"tenant_id"`
		Name        string `json:"name"`
		Description string `json:"description"`
	}{TenantID: u.TenantID}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil || in.Name == "" {
		writeError(w, http.StatusBadRequest, "name required")
		return
	}
	id := db.nextID("project")
	p := &Project{ID: id, TenantID: in.TenantID, Name: in.Name, Description: in.Description,
		OwnerID: u.ID, MemberIDs: []int{}}
	db.projects[id] = p
	writeJSON(w, http.StatusCreated, p)
}

func getProject(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	p := db.projects[id]
	if !ok || p == nil || p.TenantID != u.TenantID {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func updateProject(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	p := db.projects[id]
	if !ok || p == nil || !canSeeProject(u, p) {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	if !isManagerOrOwner(u) {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	var in struct {
		Name        *string `json:"name"`
		Description *string `json:"description"`
	}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil {
		writeError(w, http.StatusBadRequest, "json object expected")
		return
	}
	if in.Name != nil {
		p.Name = *in.Name
	}
	if in.Description != nil {
		p.Description = *in.Description
	}
	writeJSON(w, http.StatusOK, p)
}

func replaceProject(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	p := db.projects[id]
	if !ok || p == nil || p.TenantID != u.TenantID {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	var in struct {
		Name        string `json:"name"`
		Description string `json:"description"`
	}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil || in.Name == "" {
		writeError(w, http.StatusBadRequest, "name required")
		return
	}
	p.Name = in.Name
	p.Description = in.Description
	writeJSON(w, http.StatusOK, p)
}

func deleteProject(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	p := db.projects[id]
	if !ok || p == nil || p.TenantID != u.TenantID {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	for tid, t := range db.tasks {
		if t.ProjectID != id {
			continue
		}
		for cid, c := range db.comments {
			if c.TaskID == tid {
				delete(db.comments, cid)
			}
		}
		delete(db.tasks, tid)
	}
	delete(db.projects, id)
	w.WriteHeader(http.StatusNoContent)
}

func addProjectMember(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	p := db.projects[id]
	if !ok || p == nil || !canSeeProject(u, p) {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	if !isManagerOrOwner(u) {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	var in struct {
		UserID int `json:"user_id"`
	}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil || db.users[in.UserID] == nil {
		writeError(w, http.StatusBadRequest, "valid user_id required")
		return
	}
	if !contains(p.MemberIDs, in.UserID) {
		p.MemberIDs = append(p.MemberIDs, in.UserID)
	}
	writeJSON(w, http.StatusOK, p)
}

// --------------------------------------------------------------------------
// Задачи
// --------------------------------------------------------------------------

func listTasks(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	p := db.projects[id]
	if !ok || p == nil || !canSeeProject(u, p) {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	tasks := make([]*Task, 0)
	for _, t := range db.tasks {
		if t.ProjectID == id {
			tasks = append(tasks, t)
		}
	}
	sort.Slice(tasks, func(i, j int) bool { return tasks[i].ID < tasks[j].ID })
	writeJSON(w, http.StatusOK, tasks)
}

func createTask(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	p := db.projects[id]
	if !ok || p == nil || !canSeeProject(u, p) {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	if u.Role == "guest" {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	var in struct {
		Title       string `json:"title"`
		Description string `json:"description"`
		AssigneeID  *int   `json:"assignee_id"`
	}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil || in.Title == "" {
		writeError(w, http.StatusBadRequest, "title required")
		return
	}
	if in.AssigneeID != nil {
		a := db.users[*in.AssigneeID]
		if a == nil || a.TenantID != u.TenantID {
			writeError(w, http.StatusBadRequest, "invalid assignee")
			return
		}
	}
	tid := db.nextID("task")
	t := &Task{ID: tid, TenantID: p.TenantID, ProjectID: id, Title: in.Title, Description: in.Description,
		Status: "todo", AssigneeID: in.AssigneeID, CreatedBy: u.ID}
	db.tasks[tid] = t
	writeJSON(w, http.StatusCreated, t)
}

func getTask(w http.ResponseWriter, r *http.Request, _ *User) {
	id, ok := pathID(r)
	if !ok || db.tasks[id] == nil {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	writeJSON(w, http.StatusOK, db.tasks[id])
}

func updateTask(w http.ResponseWriter, r *http.Request, _ *User) {
	id, ok := pathID(r)
	t := db.tasks[id]
	if !ok || t == nil {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	updated := *t
	if err := json.NewDecoder(r.Body).Decode(&updated); err != nil {
		writeError(w, http.StatusBadRequest, "json object expected")
		return
	}
	updated.ID = t.ID
	*t = updated
	writeJSON(w, http.StatusOK, t)
}

// --------------------------------------------------------------------------
// Комментарии
// --------------------------------------------------------------------------

func listComments(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	t := db.tasks[id]
	if !ok || t == nil {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	p := db.projects[t.ProjectID]
	if p == nil || !canSeeProject(u, p) {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	comments := make([]*Comment, 0)
	for _, c := range db.comments {
		if c.TaskID == id {
			comments = append(comments, c)
		}
	}
	sort.Slice(comments, func(i, j int) bool { return comments[i].ID < comments[j].ID })
	writeJSON(w, http.StatusOK, comments)
}

func createComment(w http.ResponseWriter, r *http.Request, u *User) {
	id, ok := pathID(r)
	t := db.tasks[id]
	if !ok || t == nil || t.TenantID != u.TenantID {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	var in struct {
		Text string `json:"text"`
	}
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil || in.Text == "" {
		writeError(w, http.StatusBadRequest, "text required")
		return
	}
	cid := db.nextID("comment")
	c := &Comment{ID: cid, TenantID: t.TenantID, TaskID: id, AuthorID: u.ID, Text: in.Text}
	db.comments[cid] = c
	writeJSON(w, http.StatusCreated, c)
}

// --------------------------------------------------------------------------
// Отчёты и администрирование
// --------------------------------------------------------------------------

func projectReport(w http.ResponseWriter, r *http.Request, _ *User) {
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	report := buildProjectReport(id)
	if report == nil {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	writeJSON(w, http.StatusOK, report)
}

func adminStats(w http.ResponseWriter, _ *http.Request, _ *User) {
	ids := make([]int, 0, len(db.tenants))
	for id := range db.tenants {
		ids = append(ids, id)
	}
	sort.Ints(ids)
	stats := make([]map[string]any, 0, len(ids))
	for _, tid := range ids {
		users, projects, tasks := 0, 0, 0
		for _, u := range db.users {
			if u.TenantID == tid {
				users++
			}
		}
		for _, p := range db.projects {
			if p.TenantID == tid {
				projects++
			}
		}
		for _, t := range db.tasks {
			if t.TenantID == tid {
				tasks++
			}
		}
		stats = append(stats, map[string]any{
			"tenant_id": tid, "name": db.tenants[tid].Name,
			"users": users, "projects": projects, "tasks": tasks,
		})
	}
	writeJSON(w, http.StatusOK, stats)
}

// --------------------------------------------------------------------------
// Маршруты
// --------------------------------------------------------------------------

func main() {
	db.seed()

	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", healthz)
	mux.HandleFunc("POST /_reset", reset)

	mux.HandleFunc("POST /login", login)
	mux.HandleFunc("GET /users/me", authed(getMe))
	mux.HandleFunc("PATCH /users/me", authed(updateMe))
	mux.HandleFunc("GET /users", authed(listUsers))
	mux.HandleFunc("GET /users/{id}", authed(getUser))
	mux.HandleFunc("POST /users", authed(createUser))

	mux.HandleFunc("GET /projects", authed(listProjects))
	mux.HandleFunc("POST /projects", authed(createProject))
	mux.HandleFunc("GET /projects/{id}", authed(getProject))
	mux.HandleFunc("PATCH /projects/{id}", authed(updateProject))
	mux.HandleFunc("PUT /projects/{id}", authed(replaceProject))
	mux.HandleFunc("DELETE /projects/{id}", authed(deleteProject))
	mux.HandleFunc("POST /projects/{id}/members", authed(addProjectMember))

	mux.HandleFunc("GET /projects/{id}/tasks", authed(listTasks))
	mux.HandleFunc("POST /projects/{id}/tasks", authed(createTask))
	mux.HandleFunc("GET /tasks/{id}", authed(getTask))
	mux.HandleFunc("PATCH /tasks/{id}", authed(updateTask))

	mux.HandleFunc("GET /tasks/{id}/comments", authed(listComments))
	mux.HandleFunc("POST /tasks/{id}/comments", authed(createComment))

	mux.HandleFunc("GET /reports/project/{id}", authed(projectReport))
	mux.HandleFunc("GET /admin/stats", authed(adminStats))

	port := os.Getenv("PORT")
	if port == "" {
		port = "8000"
	}
	addr := "127.0.0.1:" + port
	log.Printf("authz-lab (go) listening on http://%s", addr)
	log.Fatal(http.ListenAndServe(addr, mux))
}
