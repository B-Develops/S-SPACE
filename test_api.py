import urllib.request, json

# Test 1: Student login
data = json.dumps({'email': 'student1@school.com', 'password': 'student123'}).encode()
req = urllib.request.Request('http://localhost:8000/auth/login', data=data, headers={'Content-Type': 'application/json'})
r = urllib.request.urlopen(req)
login_result = json.loads(r.read())
token = login_result['access_token']
print('1. Student login: OK -', login_result['user']['name'])

# Test 2: Get lessons
req = urllib.request.Request('http://localhost:8000/lessons', headers={'Authorization': 'Bearer ' + token})
r = urllib.request.urlopen(req)
lessons = json.loads(r.read())
print('2. Get lessons: OK -', len(lessons), 'lessons found')

# Test 3: Get assignments
req = urllib.request.Request('http://localhost:8000/assignments', headers={'Authorization': 'Bearer ' + token})
r = urllib.request.urlopen(req)
assignments = json.loads(r.read())
print('3. Get assignments: OK -', len(assignments), 'assignments found')

# Test 4: Submit assignment
assignment_id = assignments[0]['id']
data = json.dumps({'answer': 'x = 5, y = 3'}).encode()
req = urllib.request.Request('http://localhost:8000/assignments/' + str(assignment_id) + '/submit', data=data, headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
r = urllib.request.urlopen(req)
submission = json.loads(r.read())
print('4. Submit assignment: OK - submission ID', submission['id'])

# Test 5: Teacher login and grade
data = json.dumps({'email': 'teacher@school.com', 'password': 'teacher123'}).encode()
req = urllib.request.Request('http://localhost:8000/auth/login', data=data, headers={'Content-Type': 'application/json'})
r = urllib.request.urlopen(req)
teacher_result = json.loads(r.read())
teacher_token = teacher_result['access_token']
print('5. Teacher login: OK -', teacher_result['user']['name'])

# Test 6: Grade submission
submission_id = submission['id']
data = json.dumps({'score': 95}).encode()
req = urllib.request.Request('http://localhost:8000/submissions/' + str(submission_id) + '/grade', data=data, headers={'Authorization': 'Bearer ' + teacher_token, 'Content-Type': 'application/json'}, method='PUT')
r = urllib.request.urlopen(req)
graded = json.loads(r.read())
print('6. Grade submission: OK - score', graded['score'])

# Test 7: Get leaderboard
req = urllib.request.Request('http://localhost:8000/leaderboard', headers={'Authorization': 'Bearer ' + token})
r = urllib.request.urlopen(req)
leaderboard = json.loads(r.read())
print('7. Get leaderboard: OK -', len(leaderboard), 'students ranked')

# Test 8: Admin access
data = json.dumps({'email': 'admin@school.com', 'password': 'admin123'}).encode()
req = urllib.request.Request('http://localhost:8000/auth/login', data=data, headers={'Content-Type': 'application/json'})
r = urllib.request.urlopen(req)
admin_result = json.loads(r.read())
admin_token = admin_result['access_token']
req = urllib.request.Request('http://localhost:8000/users', headers={'Authorization': 'Bearer ' + admin_token})
r = urllib.request.urlopen(req)
users = json.loads(r.read())
print('8. Admin view users: OK -', len(users), 'users visible')

print()
print('All tests passed! MVP is working.')