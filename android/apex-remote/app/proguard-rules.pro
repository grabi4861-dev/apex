# APEX Remote ProGuard rules
-keepattributes Signature,InnerClasses,EnclosingMethod
-keep class com.linuxsujith.apexremote.** { *; }
-dontwarn okhttp3.**
-dontwarn okio.**
-dontwarn javax.annotation.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**
