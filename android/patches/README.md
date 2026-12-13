# Patch do SDK

O ReXGlue 0.13.0 nao tem camada Android. As duas referencias do projeto
(EvilNathan/cod3-android e james2doyle/borderlands-2-android-recomp) usam o
SDK 0.10.0 com uma camada Android arm64.

O workflow `android.yml` baixa o patch `rexglue-android.patch` do
EvilNathan/cod3-android, no commit `f9b9dc4563756b01ffeb821d2db4aa56853943b8`,
e aplica em cima do commit `0c7b01a0ac0479801757507d80533f662fa0815d` do
repositorio rexglue/rexglue-sdk. Nada do patch fica guardado aqui.

Licenca do SDK e do patch: BSD-3-Clause. O patch adiciona: build Android no
CMake, memoria compartilhada de convidado, fibras arm64, superficie
ANativeWindow, ponte JNI, log e arquivos no Android.
