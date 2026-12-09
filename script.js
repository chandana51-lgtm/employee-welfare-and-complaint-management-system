// 1. Mobile sidebar toggle
var btn = document.getElementById("menuBtn"), side = document.getElementById("sidebar");
if (btn && side) btn.addEventListener("click", function () { side.classList.toggle("open"); });

// 2. Auto-hide flash messages after 6 seconds
setTimeout(function () {
  document.querySelectorAll(".flash").forEach(function (f) { f.style.display = "none"; });
}, 6000);

// 3. Description character counter
var desc = document.getElementById("description"), count = document.getElementById("count");
if (desc && count) {
  var update = function () { count.textContent = desc.value.length + " / 2000"; };
  desc.addEventListener("input", update); update();
}

// 4. Check attachment type and size before upload (server checks again)
var img = document.getElementById("image");
if (img) img.addEventListener("change", function () {
  var f = img.files[0];
  if (f && (f.size > 2 * 1024 * 1024 || !/\.(png|jpe?g)$/i.test(f.name))) {
    alert("Please choose a PNG or JPG image up to 2 MB.");
    img.value = "";
  }
});

// 5. Confirm before saving an admin update
var upd = document.getElementById("updateForm");
if (upd) upd.addEventListener("submit", function (e) {
  if (!confirm("Save this status update?")) e.preventDefault();
});
