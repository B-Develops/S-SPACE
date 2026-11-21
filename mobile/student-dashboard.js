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
        ? "Your application to " + (application.schoolName || "your selected school") + " is saved on this device."
        : "Your application draft is saved on this device.";
      document.getElementById("enrollmentLink").textContent = application.status === "submitted" ? "View application" : "Continue application";
    }
  }

  if (currentPage === "class-detail") document.querySelector("#subjectName").textContent = new URLSearchParams(location.search).get("subject") || "Subject";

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
