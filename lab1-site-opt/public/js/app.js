(function () {
  document.addEventListener('DOMContentLoaded', function () {
    var reviews = [
      ['Анна', 'Лучший кофе в городе, заказываю уже второй год.'],
      ['Пётр', 'Эфиопия просто космос. Привозят быстро, зерно свежее.'],
      ['Мария', 'Брала в подарок, получатель в восторге.'],
      ['Игорь', 'Хороший эспрессо-купаж, пью каждое утро.']
    ];
    var list = document.getElementById('reviews-list');
    reviews.forEach(function (r) {
      var d = document.createElement('div');
      d.className = 'review';
      d.innerHTML = '<b>' + r[0] + '</b><p>' + r[1] + '</p>';
      list.appendChild(d);
    });

    document.querySelectorAll('.add').forEach(function (b) {
      b.addEventListener('click', function () {
        b.textContent = 'Добавлено';
      });
    });
  });

  window.addEventListener('load', function () {
    setTimeout(function () {
      var slot = document.getElementById('promo-slot');
      if (slot) {
        var p = document.createElement('div');
        p.className = 'promo';
        p.textContent = 'Скидка 10% на первый заказ по промокоду ЗЕРНО10';
        slot.appendChild(p);
      }
    }, 1200);
  });
})();