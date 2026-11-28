(() => {
  const API_URL = "http://localhost:8001";
  const pages = [
    ["feed", "Feed", "student-feed.html", "FD"],
    ["overview", "Overview", "student-overview.html", "OV"],
    ["classes", "Classes", "student-classes.html", "CL"],
    ["grades", "Grades", "student-grades.html", "GR"],
    ["profile", "Profile", "student-profile.html", "PR"]
  ];
  let user = {};
  try { user = JSON.parse(localStorage.getItem("user") || "{}"); } catch (error) { user = {}; }
  if (!user || user.role !== "student") { location.replace("login.html"); return; }

  const currentPage = document.body.dataset.studentPage;
  const currentNavPage = currentPage === "class-detail" ? "classes" : currentPage;
  const currentIndex = pages.findIndex(([id]) => id === currentNavPage);
  const nav = document.createElement("nav");
  nav.className = "student-nav";
  nav.setAttribute("aria-label", "Primary navigation");
  pages.forEach(([id, label, href, icon]) => {
    const link = document.createElement("a");
    link.href = href;
    if (id === currentNavPage) link.setAttribute("aria-current", "page");
    link.innerHTML = '<span class="student-nav-icon" aria-hidden="true">' + icon + '</span><span>' + label + '</span>';
    link.addEventListener("click", (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate(id);
    });
    nav.append(link);
  });
  document.body.append(nav);

  document.querySelectorAll("[data-student-name]").forEach((node) => {
    const firstName = user.first_name || (user.name || "").trim().split(/\s+/)[0] || "Student";
    node.textContent = node.dataset.studentName === "full" ? [user.first_name, user.last_name].filter(Boolean).join(" ") || firstName : firstName;
  });
  document.querySelectorAll("[data-student-email]").forEach((node) => node.textContent = user.email || "");

  function navigate(page) {
    const index = pages.findIndex(([id]) => id === page);
    if (index < 0 || (index === currentIndex && !(currentPage === "class-detail" && page === "classes"))) return;
    sessionStorage.setItem("studentPageDirection", index > currentIndex ? "forward" : "back");
    location.assign(pages[index][2]);
  }

  const direction = sessionStorage.getItem("studentPageDirection");
  sessionStorage.removeItem("studentPageDirection");
  if (direction === "back") document.querySelector(".student-page")?.setAttribute("data-direction", "back");

  document.querySelectorAll("[data-student-route]").forEach((link) => link.addEventListener("click", () => {
    sessionStorage.setItem("studentPageDirection", link.dataset.studentDirection || "forward");
  }));
  document.getElementById("classesList")?.addEventListener("click", (event) => {
    if (event.target.closest("a.subject-card")) sessionStorage.setItem("studentPageDirection", "forward");
  });

  document.getElementById("signOutButton")?.addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try { await fetch(API_URL + "/auth/logout", { method: "POST", credentials: "include" }); } catch (error) { /* local sign out still clears this session */ }
    ["user", "token", "refreshToken", "selectedRole"].forEach((key) => localStorage.removeItem(key));
    location.assign("index.html");
  });

  let swipeStart = null;
  document.addEventListener("touchstart", (event) => {
    if (event.touches.length !== 1 || event.target.closest("a,button,input,textarea,select,[role='tab'],.grades-table-wrap")) { swipeStart = null; return; }
    swipeStart = { x:event.touches[0].clientX, y:event.touches[0].clientY };
  }, { passive:true });
  document.addEventListener("touchend", (event) => {
    if (!swipeStart || event.changedTouches.length !== 1) return;
    const deltaX = event.changedTouches[0].clientX - swipeStart.x;
    const deltaY = event.changedTouches[0].clientY - swipeStart.y;
    swipeStart = null;
    if (Math.abs(deltaX) < 65 || Math.abs(deltaX) < Math.abs(deltaY) * 1.25) return;
    const nextIndex = currentIndex + (deltaX < 0 ? 1 : -1);
    if (nextIndex >= 0 && nextIndex < pages.length) navigate(pages[nextIndex][0]);
  }, { passive:true });

  if (currentPage === "overview") {
    let application = null;
    try { application = JSON.parse(localStorage.getItem("studentApplication:" + (user.id || user.email || "guest")) || "null"); } catch (error) { application = null; }
    if (application) {
      document.getElementById("enrollmentTitle").textContent = application.status === "submitted" ? "Application submitted" : "Continue your application";
      document.getElementById("enrollmentCopy").textContent = application.status === "submitted"
        ? "Your application to " + (application.schoolName || "your selected school") + " was submitted and is awaiting school review."
        : "Your application draft is saved in this browser.";
      document.getElementById("enrollmentLink").textContent = application.status === "submitted" ? "View application" : "Continue application";
    }
  }

  if (currentPage === "classes") loadClasses();
  if (currentPage === "class-detail") loadSubjectMaterials();

  async function studentRequest(path) {
    const token = localStorage.getItem("token");
    const response = await fetch(API_URL + path, {
      credentials:"include",
      headers:token ? { Authorization:"Bearer " + token } : {},
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
    return data;
  }

  async function loadClasses() {
    const status = document.getElementById("classesStatus");
    const list = document.getElementById("classesList");
    try {
      const classes = await studentRequest("/students/me/classes");
      list.replaceChildren();
      if (!classes.length || !classes.some((item) => item.subjects && item.subjects.length)) {
        status.textContent = "No subjects are assigned to your class yet. Ask your school administrator to connect your class and subjects.";
        status.hidden = false;
        return;
      }
      classes.forEach((schoolClass) => {
        if (!schoolClass.subjects || !schoolClass.subjects.length) return;
        const section = document.createElement("section");
        section.className = "student-class-group";
        const heading = document.createElement("h2");
        heading.textContent = schoolClass.name;
        const cards = document.createElement("div");
        cards.className = "subject-list";
        schoolClass.subjects.forEach((subject) => {
          const card = document.createElement("a");
          card.className = "subject-card";
          card.href = "student-class.html?class_id=" + encodeURIComponent(schoolClass.id) + "&subject_id=" + encodeURIComponent(subject.id);
          card.dataset.studentRoute = "";
          const icon = document.createElement("span"); icon.className = "subject-icon"; icon.setAttribute("aria-hidden", "true"); icon.textContent = (subject.code || subject.name.slice(0, 2)).toUpperCase();
          const copy = document.createElement("span"), name = document.createElement("strong"), details = document.createElement("small");
          name.textContent = subject.name; details.textContent = "Open notes and homework"; copy.append(name, details); card.append(icon, copy); cards.append(card);
        });
        section.append(heading, cards); list.append(section);
      });
      status.hidden = true;
    } catch (error) {
      status.textContent = error.message || "Your classes could not be loaded. Check your connection and try again.";
      status.className = "student-empty error";
      status.hidden = false;
    }
  }

  async function loadSubjectMaterials() {
    const status = document.getElementById("subjectStatus");
    const params = new URLSearchParams(location.search);
    const classId = params.get("class_id"), subjectId = params.get("subject_id");
    if (!classId || !subjectId) {
      status.textContent = "Choose a subject from Classes to view its materials.";
      return;
    }
    try {
      const path = "/students/me/classes/" + encodeURIComponent(classId) + "/subjects/" + encodeURIComponent(subjectId) + "/materials";
      const data = await studentRequest(path);
      document.getElementById("subjectName").textContent = data.subject.name;
      document.getElementById("className").textContent = data.class.name;
      renderMaterials("subjectNotes", data.notes || [], "No notes have been posted for this subject yet.");
      renderMaterials("subjectHomework", data.homework || [], "No homework has been posted for this subject yet.");
      status.hidden = true;
    } catch (error) {
      status.textContent = error.message || "Subject materials could not be loaded. Check your connection and try again.";
      status.className = "student-empty error";
      status.hidden = false;
    }
  }

  function renderMaterials(containerId, materials, emptyText) {
    const container = document.getElementById(containerId);
    container.replaceChildren();
    if (!materials.length) { const empty = document.createElement("p"); empty.className = "muted"; empty.textContent = emptyText; container.append(empty); return; }
    const topics = new Map();
    materials.forEach((material) => {
      const topic = material.topic || "General";
      if (!topics.has(topic)) topics.set(topic, []);
      topics.get(topic).push(material);
    });
    topics.forEach((topicMaterials, topic) => {
      const group = document.createElement("section");
      group.className = "student-topic-group";
      const heading = document.createElement("h3");
      heading.textContent = topic;
      group.appendChild(heading);
      topicMaterials.forEach((material) => {
      const item = document.createElement("article"); item.className = "homework-row";
      const title = document.createElement("strong");
      title.textContent = material.title; item.append(title);
      if (material.content) { const content = document.createElement("p"); content.textContent = material.content; item.append(content); }
      if (material.has_file) {
        const download = document.createElement("button");
        download.type = "button"; download.className = "button secondary"; download.textContent = "Download PDF";
        download.addEventListener("click", async () => {
          download.disabled = true;
          try {
            const token = localStorage.getItem("token");
            const response = await fetch(API_URL + "/students/me/materials/" + encodeURIComponent(material.id) + "/download", { credentials:"include", headers:token ? { Authorization:"Bearer " + token } : {} });
            if (!response.ok) throw new Error("The PDF could not be downloaded.");
            const objectUrl = URL.createObjectURL(await response.blob());
            const link = document.createElement("a");
            link.href = objectUrl; link.download = material.file_name || (material.title + ".pdf");
            document.body.append(link); link.click(); link.remove();
            setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
          } catch (error) {
            download.textContent = error.message || "Download failed";
          } finally { download.disabled = false; }
        });
        item.append(download);
      }
      if (material.kind === "homework" && material.due_at) { const due = document.createElement("p"); due.textContent = "Due " + new Intl.DateTimeFormat(undefined, { dateStyle:"medium" }).format(new Date(material.due_at)); item.append(due); }
      group.append(item);
      });
      container.appendChild(group);
    });
  }

  if (currentPage === "grades") loadGrades();
  async function loadGrades() {
    const notice = document.getElementById("gradesNotice");
    const rows = document.getElementById("gradesRows");
    try {
      const token = localStorage.getItem("token");
      const response = await fetch(API_URL + "/students/me/grades", { credentials:"include", headers:token ? { Authorization:"Bearer " + token } : {} });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Grades are unavailable.");
      if (!data.results || !data.results.length) { notice.textContent = "No grades have been recorded for you yet."; return; }
      document.getElementById("gradeSummary").hidden = false;
      document.getElementById("gradesTable").hidden = false;
      notice.hidden = true;
      const summary = data.summary || {};
      document.getElementById("gradesAverage").textContent = summary.average_percent == null ? "—" : summary.average_percent + "%";
      document.getElementById("gradesAssessmentCount").textContent = summary.assessment_count ?? data.results.length;
      document.getElementById("gradesSubjectCount").textContent = summary.subject_count ?? new Set(data.results.map((result) => result.subject)).size;
      data.results.forEach((result) => {
        const row = document.createElement("tr");
        [result.subject, result.title, result.assessment_type || "Assessment", result.score + " / " + result.max_score, result.graded_at ? new Intl.DateTimeFormat(undefined, { dateStyle:"medium" }).format(new Date(result.graded_at)) : "—"].forEach((value, index) => {
          const cell = document.createElement("td"); cell.textContent = value == null ? "—" : String(value); row.append(cell);
        });
        rows.append(row);
      });
    } catch (error) { notice.textContent = "Grades could not be loaded. Check your connection and try again."; notice.className = "student-empty"; }
  }
})();
