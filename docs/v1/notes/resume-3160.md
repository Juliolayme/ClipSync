# feat/resume-3160

- Cause of run 53232602524: the stand-in computer (file_peer.py) had the whole file, its last word got lost with the network, and it never answered the phone's `resume` after that. Both real apps do answer.
- Fixed there, with a check (stand_in.py) that runs inside phone_check.py.
- Found on the way, in both apps: after a second change of network the sender used an answer that was out of date and stood still for 30 s. Fixed (D298), tests in FileResumeTest.kt and test_v1_files_resume.py.
- Next: green on GitHub, then take the branch out of the workflows, put the matrix back and delete this note.
